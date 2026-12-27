"""Resident Qt interface. Each worker owns its RPC connection."""
import base64
import math
import signal
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import Qt, QThread, QTimer, Signal, Slot, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QPainter, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QFrame, QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from .client import CoreClient
from .config import PROVIDERS, MODES

STYLE = """
QWidget { color:#cad3f5; font: 14px "Inter"; background:transparent }
#card, QDialog { background:rgba(30,32,48,248); border:1px solid #494d64; border-radius:21px }
#brand { color:#c6a0f6; font: bold 14px "JetBrainsMono Nerd Font"; letter-spacing:2px }
#title { font-size:23px; font-weight:600 }
#hint { color:#a5adcb; font-size:12px }
#alert { color:#ed8796; background:#392837; padding:7px; border-radius:8px }
QPushButton, QComboBox, QLineEdit { background:#363a4f; border:1px solid transparent;
 border-radius:10px; padding:7px 10px }
QComboBox, #step { color:#8aadf4; background:#24273a }
#step { padding:5px 10px; border-radius:7px; font-size:13px }
QLineEdit { background:#181926; padding:11px }
QPushButton:hover, QComboBox:hover { background:#494d64 }
QPushButton:disabled { color:#8087a2 }
QPushButton#primary { background:#c6a0f6; color:#181926; font-weight:bold }
QPushButton#primary:hover { background:#b7bdf8 }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border:1px solid #8aadf4 }
QComboBox QAbstractItemView, QTableWidget, QHeaderView::section { background:#24273a; padding:4px }
#user { background:#393653; border-radius:14px; padding:10px 14px }
#approval { background:#303249; border:1px solid #eed49f; border-radius:12px }
QScrollBar:vertical { width:7px }
QScrollBar::handle:vertical { background:#494d64; border-radius:3px; min-height:24px }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0 }
"""


def label(text, name=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(name in ("", "alert", "user", "step"))
    return widget


def button(text, action, primary=False):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    widget.clicked.connect(action)
    if primary:
        widget.setObjectName("primary")
    return widget


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def welcome(marker):
    app = QApplication([])
    dialog = QDialog()
    dialog.setWindowTitle("Welcome to SynapseOS")
    dialog.setFixedWidth(485)
    dialog.setStyleSheet(STYLE)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(30, 30, 30, 30)
    layout.setSpacing(18)
    layout.addWidget(label("SYNAPSE OS", "brand"))
    layout.addWidget(label("Your desktop shortcuts", "title"))
    for keys, description in [("Super + S", "Show or hide the assistant"),
                              ("Super + Space", "Open the launcher"),
                              ("Ctrl + Alt + S", "Pause the assistant")]:
        layout.addLayout(row(label(keys, "step"), None, label(description)))
    layout.addWidget(label("Open Settings in Synapse to choose a provider and model.\n"
                           "Start in Observe mode to explore your system."))
    layout.addLayout(row(button("Done", dialog.reject), None,
                         button("Open assistant", dialog.accept, True)))
    dialog.show()
    marker.touch()
    if dialog.exec():
        subprocess.Popen(["synapseos-overlay"])
    return 0


class Worker(QThread):
    event = Signal(dict)
    recorded = Signal()

    def __init__(self, method, params):
        super().__init__()
        self.method = method
        self.params = params
        self.release = threading.Event()
        self.cancelled = False
        self.result = {}

    def run(self):
        try:
            if self.method == "transcribe":
                self.params = self.record()
                if self.cancelled:
                    return
            with CoreClient() as client:
                self.result = client.call("synapse/" + self.method, self.params,
                                          on_event=self.event.emit)
        except Exception as exc:
            self.result = {"status": "error", "error": str(exc)}
        finally:
            self.params = {}

    def record(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "speech.wav"
            args = ["--rate=16000", "--channels=1", str(path)]
            try:
                rec = subprocess.Popen(["pw-record", "--format=s16", *args])
            except FileNotFoundError:
                rec = subprocess.Popen(["parecord", "--file-format=wav", *args])
            while not self.release.wait(.1) and rec.poll() is None:
                pass
            rec.send_signal(signal.SIGINT)
            try:
                rec.wait(timeout=2)
            except subprocess.TimeoutExpired:
                rec.kill()
                rec.wait()
            self.recorded.emit()
            if not path.exists() or path.stat().st_size < 64:
                raise ValueError("No audio captured. Check your microphone.")
            return {"audio_b64": base64.b64encode(path.read_bytes()).decode("ascii")}


class Wave(QWidget):
    phase = 0

    def paintEvent(self, event):
        painter = QPainter(self)
        for i in range(12):
            h = round(5 + 17 * abs(math.sin(i * .56 + self.phase * .32)))
            painter.fillRect(i * 5, (self.height() - h) // 2, 3, h, QColor("#c6a0f6"))


class Answer(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenLinks(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDefaultStyleSheet("pre, code { background:#181926; color:#a6da95; "
                                             "font-family:'JetBrainsMono Nerd Font', monospace }")
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(math.ceil(size.height()) + 4))
        self.setFixedHeight(8)

    def loadResource(self, kind, url):
        # Model markdown must never load local files or remote images.
        return None

    def append_delta(self, delta):
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(delta)

    def render(self, text):
        self.document().setMarkdown(text, QTextDocument.MarkdownDialectGitHub |
                                    QTextDocument.MarkdownNoHTML)


class Overlay(QWidget):
    request_toggle = Signal()

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Synapse")
        self.setStyleSheet(STYLE)
        self.request_toggle.connect(self.toggle, Qt.QueuedConnection)
        self.jobs = {}
        self.status = {}
        self.stream = ""
        self.pending = ""
        self.step = None
        self.frame = 0
        self.card = QFrame(objectName="card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 30)
        outer.addWidget(self.card)
        root = QVBoxLayout(self.card)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(12)
        self.mode = QComboBox()
        self.mode.addItems([m.upper() for m in MODES])
        self.mode.setAccessibleName("Assistant mode")
        self.mode.textActivated.connect(lambda m: self.start("set_mode", mode=m.lower()))
        self.chip = label("…", "hint")
        self.chip.setMinimumWidth(85)
        self.new = button("New conversation", self.reset)
        self.settings = button("Settings", self.setup)
        root.addLayout(row(label("SYNAPSE", "brand"), self.mode, self.chip, None,
                           self.new, button("Audit", self.audit), self.settings))
        self.banner = label("", "alert")
        self.notice = label("", "alert")
        self.resume = button("Resume", lambda: self.start("set_paused", paused=False))
        root.addLayout(row(self.banner, self.resume))
        root.addWidget(self.notice)
        for item in self.banner, self.notice, self.resume:
            item.hide()
        self.pages = QStackedWidget()
        root.addWidget(self.pages, 1)
        self.chat = QWidget()
        self.pages.addWidget(self.chat)
        chat = QVBoxLayout(self.chat)
        chat.setContentsMargins(0, 0, 0, 0)
        self.empty = QWidget()
        empty = QVBoxLayout(self.empty)
        empty.setSpacing(18)
        empty.addWidget(label("What can I help with?", "title"), 0, Qt.AlignCenter)
        empty.addLayout(row(None, *[button(t, lambda checked=False, t=t: self.ask(t))
                                    for t in ("What's running?", "Why is my laptop hot?",
                                              "Open Firefox")], None))
        chat.addWidget(self.empty, 1)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.hide()
        chat.addWidget(self.scroll, 1)
        self.clear_history()
        self.thinking = label("Thinking…", "hint")
        chat.addWidget(self.thinking)
        self.approval = QFrame(objectName="approval")
        consent = QVBoxLayout(self.approval)
        self.summary = QTextBrowser()
        self.summary.setFrameShape(QFrame.NoFrame)
        self.summary.setFixedHeight(54)
        consent.addWidget(self.summary)
        self.allow = button("Allow once", lambda: self.decide(True), True)
        self.remember = button("Remember", lambda: self.decide(True, True))
        self.deny = button("Deny", lambda: self.decide(False))
        consent.addLayout(row(self.allow, self.remember, self.deny, None,
                              label("Enter to allow · Esc to deny", "hint")))
        chat.addWidget(self.approval)
        self.approval.hide()
        self.input = QLineEdit(placeholderText="Ask Synapse about your desktop…")
        self.input.returnPressed.connect(self.submit)
        self.mic = QPushButton("Hold to talk")
        self.mic.pressed.connect(lambda: self.start("transcribe"))
        self.mic.released.connect(self.release)
        self.wave = Wave()
        self.wave.setFixedSize(60, 28)
        self.wave.hide()
        self.send = button("Send", self.submit, True)
        chat.addLayout(row(self.input, self.wave, self.mic, self.send))
        self.build_panels()
        root.addWidget(label("Super+S   Toggle     ·     Ctrl+N   New chat     ·     Esc   Hide"
                             "     ·     Ctrl+Alt+S   Pause", "hint"), 0, Qt.AlignCenter)
        QShortcut("Ctrl+N", self, activated=self.reset)
        QShortcut("Esc", self, activated=self.escape)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(185)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.animate)
        self.animation.finished.connect(self.show_shadow)
        # Regular Python callbacks also dispatch SIGUSR1 while Qt is idle.
        self.scroll_timer = QTimer(self)
        self.scroll_timer.setSingleShot(True)
        self.scroll_timer.timeout.connect(self.scroll_end)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)
        self.sync()

    def build_panels(self):
        self.form = QWidget()
        self.pages.addWidget(self.form)
        layout = QFormLayout(self.form)
        layout.addRow(label("Assistant settings", "title"))
        self.provider = QComboBox()
        self.provider.addItems(list(PROVIDERS))
        self.provider.currentTextChanged.connect(self.defaults)
        self.model = QLineEdit()
        self.url = QLineEdit(placeholderText="https://example.com/v1")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.returnPressed.connect(self.save)
        for name, field in [("Provider", self.provider), ("Model", self.model),
                            ("Base URL", self.url), ("API key", self.key)]:
            layout.addRow(name, field)
        self.save_button = button("Save settings", self.save, True)
        layout.addRow(row(None, button("Back", self.back), self.save_button))
        self.log = QWidget()
        self.pages.addWidget(self.log)
        layout = QVBoxLayout(self.log)
        layout.addLayout(row(label("Recent activity", "title"), None,
                             button("Refresh", self.audit), button("Back", self.back)))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Time", "Event", "Tool", "Status", "Details"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def defaults(self, provider):
        url, model, _ = PROVIDERS[provider]
        self.key.clear()
        self.key.setPlaceholderText("Optional" if provider in ("ollama", "custom")
                                    else "Enter API key to save")
        self.model.setText(model)
        self.url.setText(url)
        self.url.setReadOnly(provider != "custom")

    def setup(self):
        if self.pending or self.pages.currentWidget() == self.form:
            return
        provider = self.status.get("provider", "xai")
        self.provider.setCurrentText(provider)
        self.defaults(provider)
        if self.status.get("model"):
            self.model.setText(self.status["model"])
        if self.status.get("has_key") and provider not in ("ollama", "custom"):
            self.key.setPlaceholderText("Key configured · Re-enter to save changes")
        self.pages.setCurrentWidget(self.form)
        self.provider.setFocus()
        self.fit()

    def save(self):
        provider = self.provider.currentText()
        if provider == "custom" and not self.url.text().strip():
            self.error("Enter the API base URL for your custom provider.")
            return
        self.start("set_key", provider=provider, model=self.model.text().strip(),
                   base_url=self.url.text().strip(), key=self.key.text().strip())

    def audit(self):
        self.key.clear()
        self.pages.setCurrentWidget(self.log)
        self.start("audit", limit=60)
        self.fit()

    def fill_table(self, entries):
        self.table.setRowCount(len(entries))
        for i, entry in enumerate(reversed(entries)):
            data = dict(entry)
            stamp = datetime.fromtimestamp(data.pop("ts", 0)).strftime("%H:%M:%S")
            fields = [data.pop(k, "") for k in ("event", "tool", "status")]
            details = " · ".join(f"{k} = {v}" for k, v in data.items())
            for j, value in enumerate([stamp, *fields, details]):
                item = QTableWidgetItem(str(value))
                self.table.setItem(i, j, item)
        self.table.resizeRowsToContents()

    def back(self):
        self.key.clear()
        self.pages.setCurrentWidget(self.chat)
        self.notice.hide()
        (self.allow if self.pending else self.input).setFocus()
        self.fit()

    def escape(self):
        if self.pending and self.pages.currentWidget() == self.chat:
            self.decide(False)
        else:
            self.hide()

    def keyPressEvent(self, event):
        if self.pending and self.pages.currentWidget() == self.chat and event.key() in (
                Qt.Key_Return, Qt.Key_Enter):
            focused = self.focusWidget()
            if isinstance(focused, QPushButton):
                focused.click()
            else:
                self.decide(True)
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        if "transcribe" in self.jobs:
            self.jobs["transcribe"].cancelled = True
            self.release()
        self.key.clear()
        super().hideEvent(event)

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self.show_centered()

    def show_centered(self):
        self.fit()
        self.animation.stop()
        # Fade the card itself so this works on Wayland without window opacity.
        self.fade = QGraphicsOpacityEffect()
        self.card.setGraphicsEffect(self.fade)
        self.animate(0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.animation.start()
        if self.pages.currentWidget() == self.chat:
            (self.allow if self.pending else self.input).setFocus()
        self.poll()

    def animate(self, progress):
        self.fade.setOpacity(progress)
        self.layout().setContentsMargins(24, 20 + round(10 * (1 - progress)), 24, 30)

    def show_shadow(self):
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(36)
        shadow.setOffset(0, 7)
        shadow.setColor(QColor(0, 0, 0, 155))
        self.card.setGraphicsEffect(shadow)

    def fit(self):
        geo = self.screen().availableGeometry()
        height = 410
        if self.pages.currentWidget() != self.chat:
            height = 535
        elif not self.scroll.isHidden():
            height = 250 + self.history.sizeHint().height()
            if self.pending:
                height += self.approval.sizeHint().height()
        self.resize(min(808, geo.width()), min(max(height, 410), 805, int(.85 * geo.height())))
        self.move(geo.center().x() - self.width() // 2, geo.y() + int(.08 * geo.height()))

    def tick(self):
        self.frame += 1
        if not self.isVisible():
            return
        if self.frame % 25 == 0:
            self.poll()
        if self.wave.isVisible():
            self.wave.phase = self.frame
            self.wave.update()
        if self.step and not self.pending:
            self.step.setText("◴◷◶◵"[self.frame % 4] + "  " + self.step_text)
        if self.thinking.isVisible():
            self.thinking.setText("Thinking" + "." * (self.frame // 3 % 4))

    def poll(self):
        if not self.jobs.keys() & {"set_mode", "set_paused", "set_key", "status"}:
            self.start("status")

    def start(self, method, **params):
        if method in self.jobs:
            return
        if method != "status":
            self.notice.hide()
        job = Worker(method, params)
        job.event.connect(self.on_event)
        job.recorded.connect(self.transcribing)
        job.finished.connect(self.finished)
        self.jobs[method] = job
        self.sync()
        job.start()

    def sync(self):
        busy = bool(self.jobs.keys() & {"ask", "consent", "new_conversation", "set_key"})
        voice = "transcribe" in self.jobs
        idle = not (busy or self.pending or voice)
        self.new.setEnabled(idle)
        self.settings.setEnabled(idle)
        self.mode.setEnabled("set_mode" not in self.jobs)
        self.resume.setEnabled("set_paused" not in self.jobs)
        self.allow.setEnabled(not self.status.get("paused"))
        self.remember.setEnabled(self.allow.isEnabled())
        self.save_button.setEnabled("set_key" not in self.jobs)
        self.send.setEnabled(idle and not self.status.get("paused"))
        self.mic.setEnabled(self.send.isEnabled() or (voice and not self.jobs["transcribe"].release.is_set()))
        self.input.setEnabled(not self.pending)
        self.thinking.setVisible(bool(self.jobs.keys() & {"ask", "consent"}) and
                                 not self.step and not self.stream)
        if voice and not self.jobs["transcribe"].release.is_set():
            self.mic.setText("Listening…")
            self.wave.show()
        elif not voice:
            self.mic.setText("Hold to talk")
            self.wave.hide()

    def release(self):
        if "transcribe" in self.jobs:
            self.jobs["transcribe"].release.set()

    @Slot()
    def transcribing(self):
        self.wave.hide()
        self.mic.setText("Transcribing…")
        self.mic.setEnabled(False)

    def error(self, message):
        self.notice.setText(str(message)[:350])
        self.notice.show()

    @Slot()
    def finished(self):
        job = self.sender()
        method = job.method
        del self.jobs[method]
        job.deleteLater()
        result = job.result
        self.sync()
        if job.cancelled:
            return
        if method in ("ask", "consent"):
            self.complete(result)
        elif method == "status" and self.jobs.keys() & {"set_mode", "set_paused", "set_key"}:
            return
        elif result.get("error"):
            if method == "status":
                self.resume.hide()
                self.chip.setText("OFFLINE")
                self.banner.setText("Cannot reach Synapse Core. Retrying…")
                self.banner.show()
            else:
                self.error(result["error"])
        elif method in ("status", "set_mode", "set_paused", "set_key"):
            previous = self.status
            self.status = result
            paused = result.get("paused", False)
            self.mode.setCurrentText(result.get("mode", "observe").upper())
            self.chip.setText("PAUSED" if paused else result["provider"].upper())
            self.chip.setStyleSheet("color:#ed8796;background:#392837;padding:5px;border-radius:6px"
                                    if paused else "color:#a6da95")
            self.banner.setText("Assistant paused · Actions are suspended.")
            self.resume.setVisible(paused)
            self.banner.setVisible(paused)
            if method == "set_key":
                self.clear_history()
                self.back()
            elif not result.get("ready") and previous.get("ready", True):
                self.setup()
        elif method == "new_conversation":
            self.clear_history()
            self.back()
        elif method == "audit":
            self.fill_table(result["entries"])
        elif method == "transcribe":
            text = result.get("text", "").strip()
            if text:
                self.ask(text)
            else:
                self.error("Didn’t catch that. Try again.")
        self.sync()

    def clear_history(self):
        content = QWidget()
        self.history = QVBoxLayout(content)
        self.history.setAlignment(Qt.AlignTop)
        self.history.setSpacing(9)
        self.scroll.setWidget(content)
        self.scroll.hide()
        self.empty.show()
        self.stream = ""

    def reset(self):
        if self.new.isEnabled():
            self.start("new_conversation", conversation_id="overlay")

    def submit(self):
        text = self.input.text().strip()
        if text and self.send.isEnabled():
            self.input.clear()
            self.ask(text)

    def ask(self, text):
        if not self.send.isEnabled():
            return
        self.empty.hide()
        self.scroll.show()
        user = label(text, "user")
        user.setMaximumWidth(int(self.width() * .74))
        # Stylesheet padding is not part of QLabel.sizeHint; reserve it so the
        # bubble text is not clipped on the right.
        user.ensurePolished()
        natural = user.fontMetrics().horizontalAdvance(text) + 2 * user.margin() + 90
        user.setMinimumWidth(min(natural, int(self.width() * .74)))
        user.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.history.addWidget(user, 0, Qt.AlignRight)
        self.history.addWidget(label("SYNAPSE", "brand"))
        self.answer = Answer()
        self.history.addWidget(self.answer)
        self.plan = None
        self.stream = ""
        self.start("ask", text=text, conversation_id="overlay")
        self.follow()

    def follow(self):
        if not self.scroll_timer.isActive():
            self.scroll_timer.start(16)

    def scroll_end(self):
        self.fit()
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def finish_step(self, symbol):
        if self.step:
            self.step.setText(symbol + "  " + self.step_text)
            self.step = None

    @Slot(dict)
    def on_event(self, event):
        kind = event.get("type")
        if kind == "text":
            piece = event.get("delta") or event.get("text", "")
            self.stream += piece
            self.answer.append_delta(piece)
            self.thinking.hide()
        elif kind == "tool":
            if event["phase"] == "start":
                if not self.plan:
                    self.plan = label("ACTION PLAN", "hint")
                    self.history.addWidget(self.plan)
                self.step_text = event.get("summary") or event["name"]
                self.step = label("◴  " + self.step_text, "step")
                self.history.addWidget(self.step)
                self.thinking.hide()
            else:
                self.finish_step("✓" if event.get("ok") else "✕")
        elif kind == "consent":
            self.summary.setPlainText(event["summary"])
        self.follow()

    def complete(self, result):
        status = result.get("status")
        self.stream = result.get("text") or self.stream
        self.answer.render(self.stream)
        if status == "needs_consent":
            self.pending = result["consent_id"]
            self.summary.setPlainText(result.get("summary") or self.summary.toPlainText())
            if self.step:
                self.step.setText("◇  " + self.step_text)
            self.approval.show()
            self.back()
        else:
            self.finish_step("✓" if status == "done" else "✕")
            if status == "needs_key":
                self.setup()
            elif status == "denied":
                self.history.addWidget(label("Denied · No action taken.", "hint"))
            elif status == "error":
                self.history.addWidget(label(result.get("error") or "Request failed", "alert"))
        self.follow()

    def decide(self, allow, remember=False):
        if not self.pending or (allow and self.status.get("paused")):
            return
        token, self.pending = self.pending, ""
        self.approval.hide()
        self.start("consent", id=token, decision="allow" if allow else "deny", remember=remember)
        self.input.setFocus()

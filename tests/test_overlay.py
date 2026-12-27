"""Offscreen integration test with a deliberately stalled model stream."""
import importlib.util
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "archiso/airootfs/usr/lib/synapseos"))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 unavailable")
class OverlayTests(unittest.TestCase):
    def test_stream_resume_and_reset(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from synapseos import overlay_ui as ui

        app = ui.QApplication.instance() or ui.QApplication([])
        gate = threading.Event()
        calls = []

        def rpc(method, params, on_event):
            calls.append((method, params, threading.current_thread()))
            if method == "synapse/status":
                return dict(mode="observe", ready=True, provider="xai")
            if method == "synapse/ask":
                on_event(dict(type="text", delta="Hello"))
                gate.wait(3)
                on_event(dict(type="tool", phase="start", summary="Open Firefox"))
                on_event(dict(type="consent", summary="Launch Firefox?", id="abc"))
                return dict(status="needs_consent", consent_id="abc", text="Hello")
            if method == "synapse/consent":
                on_event(dict(type="tool", phase="done", ok=True))
                on_event(dict(type="text", delta=" there"))
                return dict(status="done", text="Hello **there**")
            return {"ok": True}

        def until(check):
            deadline = time.monotonic() + 4
            while not check() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.005)
            self.assertTrue(check())

        with patch.object(ui, "CoreClient") as client:
            client.return_value.__enter__.return_value.call.side_effect = rpc
            win = ui.Overlay()
            try:
                win.show_centered()
                until(lambda: not win.jobs)
                win.ask("Launch Firefox")
                until(lambda: win.answer.toPlainText() == "Hello")
                QTest.keyClicks(win.input, "next")
                QTest.keyClick(win.input, Qt.Key_Escape)
                self.assertFalse(win.isVisible())
                win.toggle()
                self.assertEqual(win.input.text(), "next")
                gate.set()
                until(lambda: bool(win.pending))
                QTest.keyClick(win.allow, Qt.Key_Return)
                until(lambda: not win.jobs)
                self.assertEqual(win.answer.toPlainText(), "Hello there")
                self.assertIsNone(win.step)
                win.reset()
                until(lambda: not win.jobs)
                self.assertEqual(win.history.count(), 0)
                requests = {method: params for method, params, _ in calls}
                for name in ["synapse/ask", "synapse/new_conversation"]:
                    self.assertEqual(requests[name]["conversation_id"], "overlay")
                self.assertEqual(requests["synapse/consent"],
                                 dict(id="abc", decision="allow", remember=False))
                self.assertTrue(all(t != threading.current_thread() for _, _, t in calls))
            finally:
                gate.set()
                until(lambda: not win.jobs)
                win.hide()
                win.deleteLater()
                app.processEvents()

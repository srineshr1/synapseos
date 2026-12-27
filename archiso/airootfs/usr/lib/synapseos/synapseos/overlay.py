"""Super+S overlay. Thin client of synapse-core."""

from __future__ import annotations

import os
import signal
import sys

from .client import ClientError, CoreClient
from .paths import config_dir, overlay_pidfile


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--pause"]:
        try:
            with CoreClient() as cli:
                cli.call("synapse/set_paused", {"paused": True})
            return 0
        except ClientError as exc:
            print(exc, file=sys.stderr)
            return 1
    if argv == ["--resume"]:
        try:
            with CoreClient() as cli:
                cli.call("synapse/set_paused", {"paused": False})
            return 0
        except ClientError as exc:
            print(exc, file=sys.stderr)
            return 1

    if argv == ["--welcome"]:
        marker = config_dir() / "welcomed"
        if marker.exists():
            return 0
        from .overlay_ui import welcome
        return welcome(marker)

    if _toggle_existing():
        return 0

    from .overlay_ui import QApplication, Overlay
    app = QApplication(sys.argv)
    app.setApplicationName("Synapse")
    app.setQuitOnLastWindowClosed(False)
    win = Overlay()
    signal.signal(signal.SIGUSR1, lambda *_: win.request_toggle.emit())
    _write_pid()
    try:
        win.show_centered()
        return app.exec()
    finally:
        _clear_pid()


def _toggle_existing() -> bool:
    path = overlay_pidfile()
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid <= 1 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        os.kill(pid, signal.SIGUSR1)
        return True
    except OSError:
        return False


def _write_pid() -> None:
    overlay_pidfile().write_text(str(os.getpid()), encoding="utf-8")


def _clear_pid() -> None:
    try:
        overlay_pidfile().unlink()
    except OSError:
        pass

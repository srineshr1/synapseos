"""CPU quotas in private cgroup v2 leaves, never on a shared app scope."""
import os
import threading
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from .perception.proc import read_process

ROOT = Path("/sys/fs/cgroup")


class Throttles:
    def __init__(self):
        self.lock = threading.Lock()
        self.moves = {}

    def change(self, proc, percent):
        with self.lock:
            pid = proc.pid
            live = read_process(pid)
            if (not live or live.start_ticks != proc.start_ticks or live.uid != os.getuid()
                    or live.exe != proc.exe or live.comm != proc.comm):
                raise ValueError("Process changed or is not owned by this user")
            if not live.cgroup.startswith("/") or ".." in Path(live.cgroup).parts:
                raise ValueError("No usable cgroup v2 membership")
            current = ROOT / live.cgroup.lstrip("/")
            key = (pid, live.start_ticks)
            if key in self.moves:
                original, leaf = self.moves[key]
                if current != leaf:
                    raise ValueError("Process left its throttle group")
                if percent is None:
                    # systemd may have collected an empty source scope.
                    (leaf / "cpu.max").write_text("max 100000\n")
                    try:
                        (original / "cgroup.procs").write_text(f"{pid}\n")
                    except OSError as exc:
                        raise ValueError(f"Quota lifted but cannot restore original group: {exc}") from exc
                    del self.moves[key]
                    with suppress(OSError):
                        leaf.rmdir()
                    return original
                (leaf / "cpu.max").write_text(f"{percent * 1000} 100000\n")
                return leaf
            if percent is None:
                raise ValueError("No recorded throttle for this process")

            uid = os.getuid()
            delegated = ROOT / f"user.slice/user-{uid}.slice/user@{uid}.service"
            errors = []
            for parent in dict.fromkeys((delegated, current.parent, current)):
                if parent == ROOT or not parent.is_relative_to(ROOT) or not os.access(parent, os.W_OK):
                    continue
                leaf = parent / f"synapse-{pid}-{uuid4().hex[:8]}"
                try:
                    control = parent / "cgroup.subtree_control"
                    if "cpu" not in control.read_text().split():
                        control.write_text("+cpu\n")
                    leaf.mkdir()
                    try:
                        (leaf / "cpu.max").write_text(f"{percent * 1000} 100000\n")
                        (leaf / "cgroup.procs").write_text(f"{pid}\n")
                    except OSError:
                        with suppress(OSError):
                            leaf.rmdir()
                        raise
                    self.moves[key] = (current, leaf)
                    return leaf
                except OSError as exc:
                    errors.append(str(exc))
            raise ValueError("No writable delegated CPU cgroup. " + " ".join(errors))

"""Unit tests for Synapse Core — no desktop session required."""

from __future__ import annotations

import io
import json
import os
import runpy
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "archiso/airootfs/usr/lib/synapseos"

sys.path.insert(0, str(LIB))

from synapseos import ctl  # noqa: E402
from synapseos.config import Config, ModelConfig, _dump, load, save  # noqa: E402
from synapseos.mcp import read_message, write_message  # noqa: E402
from synapseos.perception.apps import DesktopApp, match_app, parse_desktop_file  # noqa: E402
from synapseos.perception.proc import (  # noqa: E402
    boot_time,
    desktop_id_from_cgroup,
    fmt_duration,
    parse_cmdline,
    parse_stat,
    read_process,
)
from synapseos.perception.store import Sampler  # noqa: E402
from synapseos.planner import PlannerError, transcribe  # noqa: E402
from synapseos.policy import Policy, is_protected  # noqa: E402
from synapseos.server import Core, client_loop  # noqa: E402
from synapseos.tools import ToolBroker, ToolError  # noqa: E402


def setUpModule():
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    env = patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "XDG_DATA_HOME": tmp.name})
    env.start()
    unittest.addModuleCleanup(env.stop)
    for key in ("XAI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "SYNAPSEOS_API_KEY"):
        os.environ.pop(key, None)


def _write_proc(root: Path, pid: int, *, comm: str, ppid: int = 1, utime: int = 10,
                stime: int = 5, start_ticks: int = 1000, rss_kb: int = 4096,
                uid: int = 1000, exe: str = "/usr/bin/sleep",
                cmdline: bytes = b"sleep\x003600\x00",
                cgroup: str = "0::/user.slice/user-1000.slice/user@1000.service/"
                               "app.slice/app-firefox-a1b2.scope",
                state: str = "S") -> None:
    d = root / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    # pid (comm) state ppid ... starttime at rest[19]
    rest = [state, str(ppid)] + ["0"] * 9 + [str(utime), str(stime)] + ["0"] * 5 + ["0", str(start_ticks)]
    (d / "stat").write_text(f"{pid} ({comm}) {' '.join(rest)}\n", encoding="utf-8")
    (d / "status").write_text(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nVmRSS:\t{rss_kb} kB\n")
    (d / "cmdline").write_bytes(cmdline)
    (d / "cgroup").write_text(cgroup + "\n")
    if exe:
        try:
            os.symlink(exe, d / "exe")
        except FileExistsError:
            pass


class ProcTests(unittest.TestCase):
    def test_parse_stat_spaces_in_comm(self) -> None:
        parsed = parse_stat("42 (Web Content) S 1 1 1 0 0 0 0 0 0 0 30 10 0 0 20 0 1 0 999 0 0")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["pid"], 42)
        self.assertEqual(parsed["comm"], "Web Content")
        self.assertEqual(parsed["utime"], 30)
        self.assertEqual(parsed["stime"], 10)
        self.assertEqual(parsed["start_ticks"], 999)

    def test_desktop_id_from_cgroup(self) -> None:
        self.assertEqual(
            desktop_id_from_cgroup(
                "/user.slice/user-1000.slice/user@1000.service/app.slice/app-firefox-a1b2.scope"
            ),
            "firefox",
        )
        self.assertEqual(
            desktop_id_from_cgroup(
                "/user.slice/user-1000.slice/user@1000.service/app.slice/"
                "app-gio-org.kde.konsole-f3.scope"
            ),
            "org.kde.konsole",
        )

    def test_elapsed_from_btime(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            procfs = Path(tmp)
            (procfs / "stat").write_text("btime 1000000\n")
            _write_proc(procfs, 9, comm="firefox", start_ticks=200, uid=os.getuid())
            now = 1000000 + 20  # 20s after boot; start_ticks=200 / 100hz = 2s
            proc = read_process(9, procfs, now=now, btime=1_000_000, hz=100)
            self.assertIsNotNone(proc)
            assert proc is not None
            self.assertAlmostEqual(proc.elapsed_sec, 18.0, places=1)
            self.assertEqual(proc.desktop_id, "firefox")

    def test_boot_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            procfs = Path(tmp)
            (procfs / "stat").write_text("cpu 1\nbtime 42\n")
            self.assertEqual(boot_time(procfs), 42.0)

    def test_fmt_duration(self) -> None:
        self.assertEqual(fmt_duration(12), "12s")
        self.assertEqual(fmt_duration(75), "1m 15s")
        self.assertEqual(fmt_duration(3700), "1h 1m")

    def test_cmdline(self) -> None:
        self.assertEqual(parse_cmdline(b"sleep\x003600\x00"), ["sleep", "3600"])


class AppTests(unittest.TestCase):
    def test_parse_and_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "firefox.desktop"
            path.write_text(
                "[Desktop Entry]\nType=Application\nName=Firefox\n"
                "Exec=firefox %u\nStartupWMClass=firefox\nIcon=firefox\n",
                encoding="utf-8",
            )
            app = parse_desktop_file(path)
            self.assertIsNotNone(app)
            assert app is not None
            self.assertEqual(app.id, "firefox")
            self.assertEqual(app.exec, "firefox")
            apps = [app, DesktopApp(id="org.kde.kate", name="Kate", exec="kate")]
            self.assertEqual(match_app("Fire", apps).id, "firefox")
            self.assertEqual(match_app("kate", apps).id, "org.kde.kate")


class PolicyTests(unittest.TestCase):
    def test_protected_set(self) -> None:
        self.assertTrue(is_protected(pid=1))
        self.assertTrue(is_protected(comm="kwin_wayland"))
        self.assertTrue(is_protected(comm="plasmashell"))
        self.assertFalse(is_protected(comm="firefox", pid=4417))

    def test_observe_blocks_launch(self) -> None:
        cfg = Config()
        cfg.policy.mode = "observe"
        pol = Policy(cfg, grants_path=Path("/tmp/does-not-exist-grants.json"))
        d = pol.check("apps_launch", {"query": "x"}, summary="Launch x")
        self.assertFalse(d.allow)
        self.assertEqual(d.reason, "observe")

    def test_assist_confirms_kill(self) -> None:
        cfg = Config()
        cfg.policy.mode = "assist"
        with tempfile.TemporaryDirectory() as tmp:
            pol = Policy(cfg, grants_path=Path(tmp) / "g.json")
            d = pol.check("proc_kill", {"pid": 9}, summary="kill 9", comm="sleep", pid=9)
            self.assertTrue(d.needs_consent)
            self.assertFalse(d.allow)
            taken = pol.take(d.consent_id)
            self.assertIsNotNone(taken)

    def test_protected_kill_denied(self) -> None:
        cfg = Config()
        pol = Policy(cfg, grants_path=Path("/tmp/does-not-exist-grants.json"))
        d = pol.check("proc_kill", {"pid": 1}, summary="kill 1", comm="systemd", pid=1)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason, "protected")


class SamplerTests(unittest.TestCase):
    def test_cgroup_is_not_the_group_key(self) -> None:
        """Children inherit the terminal's app scope; do not merge binaries."""
        with tempfile.TemporaryDirectory() as tmp:
            procfs = Path(tmp)
            (procfs / "stat").write_text(f"btime {int(time.time()) - 60}\n")
            uid = os.getuid()
            scope = (
                "0::/user.slice/user-1000.slice/user@1000.service/"
                "app.slice/app-org.kde.konsole-xx.scope"
            )
            _write_proc(
                procfs, 11, comm="konsole", uid=uid, exe="/usr/bin/konsole",
                cmdline=b"konsole\x00", cgroup=scope,
            )
            _write_proc(
                procfs, 12, comm="sleep", uid=uid, exe="/usr/bin/sleep",
                cmdline=b"sleep\x003600\x00", cgroup=scope,
            )
            sampler = Sampler(procfs=procfs, db_path=None, uid=uid)
            sampler.tick()
            keys = {g.key for g in sampler.grouped()}
            self.assertIn("konsole", keys)
            self.assertIn("sleep", keys)

    def test_running_elapsed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            procfs = Path(tmp)
            (procfs / "stat").write_text(f"btime {int(time.time()) - 120}\n")
            uid = os.getuid()
            _write_proc(procfs, 77, comm="firefox", start_ticks=0, uid=uid, rss_kb=8192)
            sampler = Sampler(procfs=procfs, db_path=None, uid=uid)
            sampler.tick()
            groups = sampler.grouped()
            self.assertTrue(groups)
            ff = next(g for g in groups if "firefox" in g.key or "firefox" in g.comms)
            self.assertGreaterEqual(ff.elapsed_sec, 100)
            self.assertIn(77, ff.pids)


class McpTests(unittest.TestCase):
    def test_newline_roundtrip(self) -> None:
        buf = io.BytesIO()
        write_message(buf, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, framed=False)
        buf.seek(0)
        msg = read_message(buf)
        self.assertEqual(msg["method"], "ping")

    def test_framed_roundtrip(self) -> None:
        buf = io.BytesIO()
        write_message(buf, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, framed=True)
        buf.seek(0)
        msg = read_message(buf)
        self.assertEqual(msg["id"], 2)

    def test_core_initialize_and_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            procfs = Path(tmp)
            (procfs / "stat").write_text(f"btime {int(time.time()) - 30}\n")
            _write_proc(procfs, 5, comm="kate", start_ticks=0, uid=os.getuid(),
                        cgroup="0::/user.slice/app.slice/app-org.kde.kate-xx.scope",
                        exe="/usr/bin/kate", cmdline=b"kate\x00")
            core = Core(Config(), procfs=procfs, db_path=None)
            core.sampler.tick()
            reply = core.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, lambda m: None)
            self.assertEqual(reply["result"]["serverInfo"]["name"], "synapseos")
            reply = core.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, lambda m: None)
            names = {t["name"] for t in reply["result"]["tools"]}
            self.assertIn("apps_running", names)
            self.assertIn("proc_list", names)
            reply = core.handle(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                 "params": {"name": "apps_running", "arguments": {}}},
                lambda m: None,
            )
            data = reply["result"]["structuredContent"]
            self.assertTrue(data["ok"])
            self.assertTrue(data["apps"])

    def test_shell_rejects_string(self) -> None:
        core = Core(Config(), procfs="/proc", db_path=None)
        tools = ToolBroker(core)
        result = tools.call("shell_run", {"argv": "rm -rf /"})
        self.assertFalse(result["ok"])
        self.assertIn("list", result["error"])

    def test_ask_needs_key(self) -> None:
        core = Core(Config(), procfs="/proc", db_path=None)
        reply = core.handle(
            {"jsonrpc": "2.0", "id": 4, "method": "synapse/ask",
             "params": {"text": "what is running"}},
            lambda m: None,
        )
        self.assertEqual(reply["result"]["status"], "needs_key")

    def test_sudo_blocked(self) -> None:
        core = Core(Config(), procfs="/proc", db_path=None)
        result = core.tools.call("shell_run", {"argv": ["sudo", "id"], "_confirmed": True})
        self.assertFalse(result["ok"])
        self.assertIn("sudo", result["error"])



def stream(*events):
    return io.BytesIO(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events))


class CoreSecurityTests(unittest.TestCase):
    def setUp(self):
        self.core = Core(Config())
        self.core.policy.mode = "assist"

    def rpc(self, method, **params):
        return self.core.handle({"id": 1, "method": method, "params": params}, lambda msg: None)["result"]

    @patch("synapseos.tools.os.kill")
    @patch("synapseos.tools.subprocess.run")
    def test_confirmation_cannot_be_forged(self, run, kill):
        with patch.object(self.core.sampler, "process", return_value=SimpleNamespace(
                pid=9999, comm="sleep", exe="/bin/sleep")):
            for name, args in [("shell_run", {"argv": ["id"]}), ("proc_kill", {"pid": 9999})]:
                args.update(_confirmed=True, confirmed=True, skip_consent=True)
                for result in (self.core.tools.call(name, args),
                               self.rpc("tools/call", name=name, arguments=args)["structuredContent"]):
                    self.assertEqual(result["status"], "needs_consent")
                    pending = self.core.policy.pending[result["consent_id"]]
                    self.assertNotIn("_confirmed", pending.arguments)
        run.assert_not_called()
        kill.assert_not_called()

    def test_wrapped_escalation(self):
        commands = [[wrapper, "/usr/bin/sudo", "id"]
                    for wrapper in ("env", "nice", "nohup", "timeout", "xargs", "setsid")]
        commands += [[shell, "-lc", "true; /bin/doas id"] for shell in ("bash", "sh", "zsh", "fish", "dash")]
        commands += [["su", "-"], ["machinectl", "shell"], ["systemd-run", "--uid=0", "id"],
                     ["/usr/bin/pkexec", "id"], ["run0"], ["sh", "-c", "s'u'do id"]]
        for argv in commands:
            with self.subTest(argv=argv):
                self.assertIn("not allowed", self.core.tools.call("shell_run", {"argv": argv})["error"])

    @patch("synapseos.tools.subprocess.run")
    def test_control_policy_and_approval(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout="ok")
        for name, args in [("wifi", {"action": "status"}), ("volume", {"action": "mute"}),
                           ("brightness", {"action": "set", "percent": 40}),
                           ("pkg_install", {"packages": ["git"]}), ("sleep", {})]:
            self.core.policy.mode = "observe"
            self.assertEqual(self.core.tools.call(name, args)["reason"], "observe")
            self.core.policy.mode = "assist"
            result = self.core.tools.call(name, args)
            self.assertEqual(result["status"], "needs_consent")
            self.core.policy.paused = True
            blocked = self.rpc("synapse/consent", id=result["consent_id"], decision="allow")
            self.assertEqual(blocked["executed"]["reason"], "paused")
            self.core.policy.paused = False
        run.assert_not_called()
        self.core.policy.mode = "act"
        for name, args in [("sleep", {}), ("pkg_install", {"packages": ["git"]})]:
            cid = self.core.tools.call(name, args)["consent_id"]
            self.assertTrue(self.rpc("synapse/consent", id=cid, decision="allow", remember=True)["executed"]["ok"])
            self.assertEqual(self.core.tools.call(name, args)["status"], "needs_consent")
            self.assertEqual(self.rpc("synapse/consent", id=cid, decision="allow")["status"], "error")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0][-2:], ["pkg_install", "git"])

    def test_control_validation(self):
        for packages in ([], ["--config"], ["/tmp/pkg"], ["a;b"], ["a b"], "foo", ["a\n"]):
            self.assertIn("error", self.core.tools.call("pkg_install", {"packages": packages}))
        for percent in (True, -1, 101, "30"):
            self.assertIn("error", self.core.tools.call("volume", {"action": "set", "percent": percent}))

    @patch("synapseos.planner.urllib.request.urlopen")
    def test_chat_stream_history_and_reset(self, urlopen):
        self.core.cfg.model = ModelConfig("ollama")
        def answer():
            return stream({"choices": [{"delta": {"content": "one"}}]},
                          {"choices": [{"delta": {"content": " two"}, "finish_reason": "stop"}]})
        urlopen.side_effect = [answer() for _ in range(4)]
        events = []
        for session in ("a", "a", "b", "a"):
            self.core.handle({"id": 1, "method": "synapse/ask",
                              "params": {"text": "hello", "conversation_id": session}}, events.append)
            if session == "b":
                self.rpc("synapse/new_conversation", conversation_id="a")
        self.assertEqual([e["params"]["delta"] for e in events[:2]], ["one", " two"])
        requests = [json.loads(c.args[0].data) for c in urlopen.call_args_list]
        self.assertEqual([len(r["messages"]) for r in requests], [2, 4, 2, 2])
        self.assertTrue(requests[0]["stream"])
        self.assertEqual(requests[1]["messages"][2]["content"], "one two")

    @patch("synapseos.planner.urllib.request.urlopen")
    @patch("synapseos.tools.subprocess.run")
    def test_streamed_call_resumes_once(self, run, urlopen):
        self.core.cfg.model = ModelConfig("openai", api_key="test")
        run.return_value = SimpleNamespace(stdout="ok", stderr="", returncode=0)
        first = {"index": 0, "id": "call-1", "function": {"name": "shell_run", "arguments": '{"argv":'}}
        last = {"index": 0, "function": {"arguments": '["id"],"_confirmed":true}'}}
        urlopen.side_effect = [
            stream({"choices": [{"delta": {"tool_calls": [first]}}]},
                   {"choices": [{"delta": {"tool_calls": [last]}, "finish_reason": "tool_calls"}]}),
            stream({"choices": [{"delta": {"content": "done"}, "finish_reason": "stop"}]})]
        result = self.rpc("synapse/ask", text="run id")
        run.assert_not_called()
        result = self.rpc("synapse/consent", id=result["consent_id"], decision="allow")
        self.assertEqual(result["text"], "done")
        run.assert_called_once()
        messages = json.loads(urlopen.call_args.args[0].data)["messages"]
        self.assertEqual(messages[-1]["tool_call_id"], "call-1")

    @patch("synapseos.planner.urllib.request.urlopen")
    def test_xai_stream_and_tool_loop(self, urlopen):
        self.core.cfg.model.api_key = "test"
        call = {"type": "function_call", "name": "policy_status", "arguments": "{}", "call_id": "abc"}
        urlopen.side_effect = [
            stream({"type": "response.completed", "response": {"id": "r1", "output": [call]}}),
            stream({"type": "response.output_text.delta", "delta": "assist"},
                   {"type": "response.completed", "response": {"id": "r2", "output": []}})]
        self.assertEqual(self.rpc("synapse/ask", text="mode?")["text"], "assist")
        self.assertEqual(json.loads(urlopen.call_args.args[0].data)["previous_response_id"], "r1")

    @patch("synapseos.planner.urllib.request.urlopen")
    def test_voice_fallback(self, urlopen):
        cfg = Config(model=ModelConfig("ollama"))
        with self.assertRaises(PlannerError):
            transcribe(cfg, b"wav")
        urlopen.return_value = io.BytesIO(b'{"text":"hello"}')
        with patch.dict(os.environ, OPENAI_API_KEY="key"):
            self.assertEqual(transcribe(cfg, b"wav"), "hello")
        self.assertEqual(urlopen.call_args.args[0].full_url, "https://api.openai.com/v1/audio/transcriptions")

    def test_private_quota_and_undo(self):
        proc = SimpleNamespace(uid=os.getuid(), pid=9999, start_ticks=1, comm="sleep",
                               exe="/bin/sleep", cgroup="/session/shared")
        with tempfile.TemporaryDirectory() as tmp, patch("synapseos.throttle.ROOT", Path(tmp)), \
                patch("synapseos.throttle.read_process", return_value=proc), \
                patch.object(self.core.sampler, "process", return_value=proc):
            parent = Path(tmp) / "session"
            shared = parent / "shared"
            shared.mkdir(parents=True)
            (parent / "cgroup.subtree_control").write_text("cpu")
            self.core.policy.mode = "act"
            group = Path(self.core.tools.call("proc_throttle", {"pid": 9999})["cgroup"])
            self.assertEqual((group / "cpu.max").read_text(), "25000 100000\n")
            self.assertFalse((shared / "cpu.max").exists())
            proc.cgroup = "/" + str(group.relative_to(tmp))
            self.assertTrue(self.core.tools.call("proc_unthrottle", {"pid": 9999})["ok"])
            self.assertEqual((shared / "cgroup.procs").read_text(), "9999\n")

    def test_cli_consent_tty_only(self):
        pending = {"status": "needs_consent", "summary": "Mute audio", "consent_id": "123"}
        for tty in (False, True):
            cli = Mock()
            cli.call.side_effect = [pending, {"status": "done", "text": "Muted"}]
            args = SimpleNamespace(cmd="ask", text=["mute"], conversation="cli")
            with patch("sys.stdin.isatty", return_value=tty), patch("builtins.input", return_value="r"), \
                    patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(ctl._dispatch(cli, args), 0)
            if tty:
                self.assertEqual(cli.call.call_args.args, ("synapse/consent", {
                    "id": "123", "decision": "allow", "remember": True}))
                self.assertIn("Muted", out.getvalue())
            else:
                cli.call.assert_called_once()
                self.assertIn("consent_id=123", out.getvalue())

    def test_helper_only_executes_named_packages(self):
        helper = str(LIB / "synapseos-system-helper")
        with patch("os.execve") as execute, patch("os.chdir"):
            for args in (["shell", "id"], ["pkg_install", "--help"], ["pkg_install", "/tmp/foo"],
                         ["pkg_install", "a;id"], ["pkg_install"]):
                with patch.object(sys, "argv", [helper, *args]), self.assertRaises(SystemExit):
                    runpy.run_path(helper)
            execute.assert_not_called()
            with patch.object(sys, "argv", [helper, "pkg_install", "git", "python-requests"]):
                runpy.run_path(helper)
            path, argv, env = execute.call_args.args
            self.assertEqual(path, "/usr/bin/pacman")
            self.assertEqual(argv[-3:], ["--", "git", "python-requests"])
            self.assertEqual(env["PATH"], "/usr/bin")

    def test_live_socket_events_precede_reply(self):
        client, server = socket.socketpair()
        client.settimeout(3)
        release = threading.Event()
        def handle(req, emit, session):
            emit({"method": "synapse/event", "params": {"type": "text", "delta": "hi"}})
            release.wait(5)
            return {"id": req["id"], "result": "done"}
        with patch.object(self.core, "handle", side_effect=handle), client, client.makefile("rwb") as fp:
            worker = threading.Thread(target=client_loop, args=(self.core, server), daemon=True)
            worker.start()
            try:
                write_message(fp, {"id": 1, "method": "synapse/ask"}, framed=False)
                self.assertEqual(read_message(fp)["params"]["delta"], "hi")
                release.set()
                self.assertEqual(read_message(fp)["result"], "done")
            finally:
                release.set()
                client.shutdown(socket.SHUT_RDWR)
                worker.join(3)
            self.assertFalse(worker.is_alive())

    def test_configure_ollama_without_key(self):
        status = self.rpc("synapse/set_key", provider="ollama", model="example")
        self.assertEqual(status["provider"], "ollama")
        self.assertEqual(status["model"], "example")
        self.assertTrue(status["ready"])
        self.assertFalse(status["has_key"])

    def test_provider_config_and_default(self):
        self.assertEqual(Config().policy.mode, "observe")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text('[model]\nprovider="openrouter"\n')
            cfg = load(path)
            self.assertEqual(cfg.model.base_url, "https://openrouter.ai/api/v1")
            with patch.dict(os.environ, XAI_API_KEY="wrong", OPENROUTER_API_KEY="right"):
                self.assertEqual(cfg.api_key(), "right")


class ConfigTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            cfg = Config()
            cfg.model.api_key = "xai-test"
            cfg.policy.mode = "observe"
            save(cfg, path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            loaded = load(path)
            self.assertEqual(loaded.model.api_key, "xai-test")
            self.assertEqual(loaded.policy.mode, "observe")
            self.assertIn("[model]", _dump(cfg))


class DesktopConfigTests(unittest.TestCase):
    def test_kwin_uses_breeze_decorations(self) -> None:
        for rel in (
            "archiso/airootfs/etc/xdg/kwinrc",
            "archiso/airootfs/etc/skel/.config/kwinrc",
            "archiso/airootfs/usr/share/plasma/look-and-feel/"
            "Catppuccin-Macchiato-Mauve/contents/defaults",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("library=org.kde.breeze", text, rel)
            self.assertIn("theme=Breeze", text, rel)
            self.assertNotIn("aurorae", text, rel)

    def test_scale_bounce_and_firefox_ssd(self) -> None:
        effect = ROOT / "archiso/airootfs/usr/share/synapseos/kwin/scale-main.js"
        self.assertTrue(effect.is_file())
        self.assertIn("OutBounce", effect.read_text(encoding="utf-8"))
        pref = ROOT / "archiso/airootfs/usr/lib/firefox/defaults/pref/synapseos.js"
        self.assertIn("browser.tabs.inTitlebar", pref.read_text(encoding="utf-8"))
        kwinrc = (ROOT / "archiso/airootfs/etc/xdg/kwinrc").read_text(encoding="utf-8")
        self.assertIn("scaleEnabled=true", kwinrc)
        self.assertIn("synapseosjumpEnabled=false", kwinrc)
        self.assertIn("magiclampEnabled=true", kwinrc)
        self.assertIn("blurEnabled=true", kwinrc)
        self.assertIn("better_blur_dxEnabled=true", kwinrc)
        self.assertIn("synapseosfrostEnabled=true", kwinrc)

    def test_jetbrains_fonts_and_konsole_profile(self) -> None:
        kde = (ROOT / "archiso/airootfs/etc/skel/.config/kdeglobals").read_text(
            encoding="utf-8"
        )
        self.assertIn("font=JetBrainsMono Nerd Font,", kde)
        self.assertIn("JetBrainsMono Nerd Font Mono", kde)
        self.assertNotIn("JetBrainsMono NFP,", kde)
        profile = (
            ROOT / "archiso/airootfs/etc/skel/.local/share/konsole/SynapseOS.profile"
        ).read_text(encoding="utf-8")
        self.assertIn("JetBrainsMono Nerd Font Mono", profile)
        desk = (
            ROOT / "archiso/airootfs/etc/skel/.local/share/applications/"
            "org.kde.konsole.desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("--profile SynapseOS.profile", desk)
        self.assertIn("NoDisplay=true", desk)
        kitty_conf = (
            ROOT / "archiso/airootfs/etc/skel/.config/kitty/kitty.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("background_opacity 0.78", kitty_conf)
        self.assertIn("background_blur 32", kitty_conf)
        self.assertIn("JetBrainsMono Nerd Font Mono", kitty_conf)
        frost = (
            ROOT / "archiso/airootfs/usr/share/kwin/effects/synapseosfrost/"
            "contents/code/main.js"
        )
        self.assertTrue(frost.is_file())
        frost_js = frost.read_text(encoding="utf-8")
        self.assertIn("WindowForceBlurRole", frost_js)
        self.assertIn("window.dock", frost_js)
        frost_img = (
            ROOT / "archiso/airootfs/usr/share/backgrounds/synapseos/"
            "desktop-frost.jpg"
        )
        self.assertTrue(frost_img.is_file())
        self.assertGreater(frost_img.stat().st_size, 10_000)
        self.assertTrue(
            (ROOT / "archiso/airootfs/usr/share/synapseos/frost-noise.png").is_file()
        )
        self.assertTrue((ROOT / "tools/gen-frost.py").is_file())
        kde = ROOT / "archiso/airootfs/etc/skel/.config/kdeglobals"
        self.assertIn("TerminalApplication=kitty", kde.read_text(encoding="utf-8"))
        rules = (
            ROOT / "archiso/airootfs/etc/skel/.config/kwinrulesrc"
        ).read_text(encoding="utf-8")
        # Browsers must be listed before the catch-all or they stay translucent.
        self.assertIn(
            "rules=a11e0001-5e0f-4b10-9c0d-000000000004,a11e0001-5e0f-4b10-9c0d-000000000002,a11e0001-5e0f-4b10-9c0d-000000000003,a11e0001-5e0f-4b10-9c0d-000000000001",
            rules,
        )
        self.assertIn("org.synapseos.menu", rules)
        chrome = ROOT / "archiso/airootfs/usr/bin/synapseos-apply-chrome"
        self.assertTrue(chrome.is_file())
        text = chrome.read_text(encoding="utf-8")
        self.assertIn("isEffectLoaded better_blur_dx", text)
        self.assertIn("blurEnabled true", text)
        self.assertIn("loadEffect blur", text)
        self.assertIn("loadEffect synapseosfrost", text)
        # Better Blur DX reports loaded but composites nothing on virgl:
        # a VM must always end up on stock blur + frost, never DX.
        self.assertIn("systemd-detect-virt -q", text)
        self.assertIn("unloadEffect better_blur_dx", text)
        self.assertIn("desktop-frost.jpg", text)
        self.assertIn("BlurStrength 7", text)
        gfx = (
            ROOT / "archiso/airootfs/etc/profile.d/synapseos-graphics.sh"
        ).read_text(encoding="utf-8")
        # O is fatal when OpenGL cannot start. Prefer Vulkan-off instead.
        self.assertNotIn('KWIN_COMPOSE="${KWIN_COMPOSE:-O}"', gfx)
        self.assertIn('KWIN_COMPOSE="${KWIN_COMPOSE:-Q}"', gfx)
        self.assertIn('KWIN_DISABLE_VULKAN="${KWIN_DISABLE_VULKAN:-1}"', gfx)
        self.assertIn('QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"', gfx)
        self.assertIn("systemd-detect-virt", gfx)
        gen = (
            ROOT
            / "archiso/airootfs/usr/lib/systemd/user-environment-generators"
            / "30-synapseos-graphics"
        )
        self.assertTrue(gen.is_file())
        self.assertTrue(stat.S_IXUSR & gen.stat().st_mode)
        self.assertIn("synapseos-graphics.sh", gen.read_text(encoding="utf-8"))
        env = (
            ROOT / "archiso/airootfs/etc/xdg/plasma-workspace/env/"
            "synapseos-graphics.sh"
        )
        self.assertTrue(env.is_file())
        fix = ROOT / "archiso/airootfs/usr/bin/synapseos-fix-blur"
        self.assertTrue(fix.is_file())
        self.assertTrue(stat.S_IXUSR & fix.stat().st_mode)
        fix_text = fix.read_text(encoding="utf-8")
        self.assertIn("kwin_wayland --replace", fix_text)
        self.assertIn("systemd-detect-virt -q", fix_text)
        self.assertIn("unloadEffect better_blur_dx", fix_text)
        pkgs = (ROOT / "archiso/packages.x86_64").read_text(encoding="utf-8")
        self.assertRegex(pkgs, r"(?m)^vulkan-swrast$")
        self.assertRegex(pkgs, r"(?m)^vulkan-virtio$")
        hotfix = ROOT / "tools/live-hotfix-desktop.sh"
        self.assertIn("synapseosfrost", hotfix.read_text(encoding="utf-8"))
        runner = ROOT / "tools/run-iso.sh"
        self.assertTrue(runner.is_file())
        text = runner.read_text(encoding="utf-8")
        self.assertIn("virtio-vga-gl", text)
        self.assertIn("qcow2", text)
        self.assertIn("if=virtio", text)
        self.assertIn("sdl,gl=on", text)
        self.assertIn("do not use sudo", text)

    def test_aether_plasma_hook_prefers_rendered_template(self) -> None:
        hook = (
            ROOT / "archiso/airootfs/etc/skel/.config/aether/custom/plasma/"
            "post-apply.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("omarchy/themes/aether", hook)
        # Must not treat the installed scheme as the first source.
        first_src = hook.split("for cand in")[1].split("do")[0]
        self.assertIn("omarchy/themes/aether", first_src)
        self.assertNotIn("color-schemes/Aether.colors", first_src)
        pkgs = (ROOT / "archiso/packages.x86_64").read_text(encoding="utf-8")
        self.assertRegex(pkgs, r"(?m)^aether$")
        self.assertRegex(pkgs, r"(?m)^gtk-layer-shell$")
        desk = (
            ROOT / "archiso/airootfs/usr/share/synapseos/aether/aether.desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("WEBKIT_DISABLE_COMPOSITING_MODE=1", desk)
        custom = (
            ROOT / "archiso/airootfs/root/customize_airootfs.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("aether.desktop", custom)
        self.assertIn("kwin-wayland/scripts/synapseostile", custom)

    def test_plymouth_is_wired(self) -> None:
        pkgs = (ROOT / "archiso/packages.x86_64").read_text(encoding="utf-8")
        self.assertRegex(pkgs, r"(?m)^plymouth$")
        hooks = (
            ROOT / "archiso/airootfs/etc/mkinitcpio.conf.d/archiso.conf"
        ).read_text(encoding="utf-8")
        self.assertRegex(hooks, r"HOOKS=\(.*\budev plymouth\b")
        ply = ROOT / "archiso/airootfs/usr/share/plymouth/themes/synapseos"
        self.assertTrue((ply / "synapseos.plymouth").is_file())
        self.assertTrue((ply / "synapseos.script").is_file())
        self.assertTrue((ply / "logo.png").is_file())
        conf = (
            ROOT / "archiso/airootfs/etc/plymouth/plymouthd.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("Theme=synapseos", conf)
        settings = (
            ROOT / "archiso/airootfs/etc/calamares/settings.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("shellprocess@plymouth", settings)
        inject = ROOT / "archiso/airootfs/usr/share/synapseos/inject-plymouth.sh"
        self.assertTrue(inject.is_file())

    def test_quiet_splash_is_the_default_boot(self) -> None:
        grub = (ROOT / "archiso/grub/grub.cfg").read_text(encoding="utf-8")
        default_block = grub.split("menuentry \"SynapseOS\"", 1)[1].split("submenu", 1)[0]
        self.assertIn("quiet", default_block)
        self.assertIn("splash", default_block)
        self.assertIn("copytoram=n", default_block)
        self.assertIn("cow_spacesize=1G", default_block)
        self.assertIn("systemd.gpt_auto=no", default_block)
        self.assertIn("libata.force=noncq", default_block)
        self.assertNotIn("copytoram=y", default_block)
        self.assertNotIn("safegfx", default_block)
        gen = (
            ROOT
            / "archiso/airootfs/etc/systemd/system-generators/"
            "systemd-gpt-auto-generator"
        ).read_text(encoding="utf-8")
        self.assertTrue(gen.startswith("#!"))
        self.assertIn("exit 0", gen)
        self.assertGreater(len(gen.strip()), 20)
        self.assertIn("timeout=5", grub)
        self.assertNotIn("selected_item_pixmap_style", grub)
        theme = (ROOT / "archiso/grub/theme/theme.txt").read_text(encoding="utf-8")
        self.assertNotIn("selected_item_pixmap_style", theme)
        installed = (
            ROOT / "archiso/airootfs/etc/default/grub"
        ).read_text(encoding="utf-8")
        self.assertIn("quiet splash", installed)
        self.assertIn('GRUB_TIMEOUT=3', installed)
        grubcfg = (
            ROOT / "archiso/airootfs/etc/calamares/modules/grubcfg.conf"
        ).read_text(encoding="utf-8")
        self.assertIn('"splash"', grubcfg)
        self.assertIn("GRUB_TIMEOUT: 3", grubcfg)

    def test_live_boot_does_not_copy_the_os_into_ram(self) -> None:
        grub = (ROOT / "archiso/grub/grub.cfg").read_text(encoding="utf-8")
        default_block = grub.split('menuentry "SynapseOS"', 1)[1].split("submenu", 1)[0]
        self.assertIn("copytoram=n", default_block)
        self.assertIn("systemd.gpt_auto=no", default_block)
        self.assertIn("libata.force=noncq", default_block)
        self.assertNotIn("copytoram=y", default_block)
        self.assertIn("archlinux-copytoram", grub)
        ram_block = grub.split("archlinux-copytoram", 1)[1].split("}", 1)[0]
        self.assertIn("copytoram=y", ram_block)
        self.assertIn("systemd.gpt_auto=no", ram_block)
        self.assertIn("libata.force=noncq", ram_block)
        loop = (ROOT / "archiso/grub/loopback.cfg").read_text(encoding="utf-8")
        loop_default = loop.split('menuentry "SynapseOS"', 1)[1].split("submenu", 1)[0]
        self.assertIn("copytoram=n", loop_default)
        self.assertIn("systemd.gpt_auto=no", loop_default)
        self.assertIn("libata.force=noncq", loop_default)
        syslinux = (
            ROOT / "archiso/syslinux/archiso_sys-linux.cfg"
        ).read_text(encoding="utf-8")
        first_append = [
            line for line in syslinux.splitlines() if line.startswith("APPEND ")
        ][0]
        self.assertIn("copytoram=n", first_append)
        self.assertIn("cow_spacesize=1G", first_append)
        self.assertIn("systemd.gpt_auto=no", first_append)
        self.assertIn("libata.force=noncq", first_append)
        self.assertIn("copytoram=y", syslinux)
        pxe = (
            ROOT / "archiso/syslinux/archiso_pxe-linux.cfg"
        ).read_text(encoding="utf-8")
        self.assertIn("copytoram=n", pxe)
        installed = (
            ROOT / "archiso/airootfs/etc/default/grub"
        ).read_text(encoding="utf-8")
        self.assertNotIn("copytoram", installed)

    def test_dock_and_welcome(self):
        root = ROOT / "archiso/airootfs"
        config = (root / "etc/skel/.config/plasma-org.kde.plasma.desktop-appletsrc").read_text()
        script = (root / "usr/share/synapseos/dock.js").read_text()
        self.assertIn("AppletOrder=7;5;4;3", config)
        position = 0
        for index, name in zip((7, 5, 4, 3), ("kickoff", "icontasks", "systemtray", "digitalclock")):
            plugin = "org.kde.plasma." + name
            position = script.index(f'panel.addWidget("{plugin}")', position)
            section = config.split(f"[Containments][2][Applets][{index}]")[1].split("\n\n")[0]
            self.assertIn("plugin=" + plugin, section)
        self.assertIn("VERSION=12", (root / "usr/bin/synapseos-apply-dock").read_text())
        entry = root / "etc/xdg/autostart/synapseos-welcome.desktop"
        self.assertIn("Exec=/usr/bin/synapseos-overlay --welcome", entry.read_text())
        self.assertIn("pyside6", (root.parent / "packages.x86_64").read_text().splitlines())

    def test_sddm_and_ksplash_are_synapseos(self) -> None:
        sddm = (
            ROOT / "archiso/airootfs/etc/sddm.conf.d/10-synapseos.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("Current=catppuccin-macchiato-mauve", sddm)
        theme = ROOT / "archiso/airootfs/usr/share/sddm/themes/catppuccin-macchiato-mauve"
        self.assertTrue((theme / "Main.qml").is_file())
        self.assertIn('Background="backgrounds/synapseos.png"', (theme / "theme.conf").read_text())
        self.assertEqual(str((theme / "backgrounds/synapseos.png").readlink()),
                         "/usr/share/backgrounds/synapseos/desktop.png")
        self.assertTrue(
            (
                ROOT / "archiso/airootfs/usr/share/backgrounds/synapseos/desktop.png"
            ).is_file()
        )
        defaults = (
            ROOT
            / "archiso/airootfs/usr/share/plasma/look-and-feel/"
            "Catppuccin-Macchiato-Mauve/contents/defaults"
        ).read_text(encoding="utf-8")
        self.assertIn("Theme=Catppuccin-Macchiato-Mauve", defaults)
        self.assertNotIn("Catppuccin-Macchiato-Mauve-splash", defaults)
        splash = (
            ROOT
            / "archiso/airootfs/usr/share/plasma/look-and-feel/"
            "Catppuccin-Macchiato-Mauve/contents/splash/Splash.qml"
        )
        self.assertTrue(splash.is_file())

    def test_installed_system_gets_a_real_pacman_keyring(self) -> None:
        post = (
            ROOT / "archiso/airootfs/usr/share/synapseos/postinstall.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("pacman-key --init", post)
        self.assertIn("pacman-key --populate archlinux", post)
        # Must rebuild the keyring *after* the live tmpfs unit is removed,
        # otherwise we populate a directory that is about to vanish.
        self.assertLess(
            post.index("etc-pacman.d-gnupg.mount"),
            post.index("pacman-key --init"),
        )
        self.assertLess(
            post.index("pacman-key --init"),
            post.index("pacman -Rns --noconfirm calamares"),
        )
        pkgs = (ROOT / "archiso/packages.x86_64").read_text(encoding="utf-8")
        self.assertRegex(pkgs, r"(?m)^obs-studio$")

    def test_omarchy_style_workflow_is_wired(self) -> None:
        cli = ROOT / "archiso/airootfs/usr/bin/synapseos"
        self.assertTrue(cli.is_file())
        self.assertTrue(stat.S_IXUSR & cli.stat().st_mode)
        text = cli.read_text(encoding="utf-8")
        self.assertIn("synapseos-menu", text)
        self.assertIn("synapseos-install", text)
        self.assertIn("synapseos-pkg", text)
        for name in (
            "synapseos-menu",
            "synapseos-install",
            "synapseos-install-dev-env",
            "synapseos-install-docker-dbs",
            "synapseos-pkg",
            "synapseos-launch",
            "synapseos-keybindings",
            "synapseos-toggle",
        ):
            path = ROOT / "archiso/airootfs/usr/share/synapseos/bin" / name
            self.assertTrue(path.is_file(), name)
            self.assertTrue(stat.S_IXUSR & path.stat().st_mode, name)
        keys = (
            ROOT / "archiso/airootfs/usr/share/synapseos/keybindings.txt"
        ).read_text(encoding="utf-8")
        self.assertIn("Super + Space", keys)
        self.assertIn("Super + Return", keys)
        shortcuts = (
            ROOT / "archiso/airootfs/etc/xdg/kglobalshortcutsrc"
        ).read_text(encoding="utf-8")
        self.assertIn("Meta+Space", shortcuts)
        self.assertIn("Meta+Return", shortcuts)
        self.assertIn("Meta+Shift+F", shortcuts)
        self.assertIn("Meta+K", shortcuts)
        self.assertIn("synapseos-menu.desktop", shortcuts)
        skel_keys = (
            ROOT / "archiso/airootfs/etc/skel/.config/kglobalshortcutsrc"
        ).read_text(encoding="utf-8")
        self.assertEqual(shortcuts, skel_keys)
        menu_desk = (
            ROOT / "archiso/airootfs/usr/share/applications/synapseos-menu.desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("Exec=synapseos menu", menu_desk)
        self.assertIn("X-KDE-Shortcuts=Meta+Space", menu_desk)
        zshrc = (ROOT / "archiso/airootfs/etc/skel/.zshrc.local").read_text(
            encoding="utf-8"
        )
        self.assertFalse(
            (ROOT / "archiso/airootfs/etc/skel/.zshrc").exists(),
            "airootfs must not ship /etc/skel/.zshrc; grml-zsh-config owns it",
        )
        self.assertIn("starship init zsh", zshrc)
        self.assertIn("zoxide init zsh", zshrc)
        self.assertIn("mise activate zsh", zshrc)
        pkgs = (ROOT / "archiso/packages.x86_64").read_text(encoding="utf-8")
        for pkg in (
            "btop",
            "starship",
            "zoxide",
            "gum",
            "mise",
            "lazydocker",
            "wl-clipboard",
            "mpv",
        ):
            self.assertRegex(pkgs, rf"(?m)^{pkg}$")
        install = (
            ROOT / "archiso/airootfs/usr/share/synapseos/bin/synapseos-install"
        ).read_text(encoding="utf-8")
        self.assertIn("dev-env", install)
        self.assertIn("docker-dbs", install)
        self.assertIn("browser", install)

    def test_hyprland_mode_toggle_is_wired(self) -> None:
        script = (
            ROOT / "archiso/airootfs/usr/share/kwin/scripts/synapseostile"
            / "contents/code/main.js"
        )
        self.assertTrue(script.is_file())
        js = script.read_text(encoding="utf-8")
        self.assertIn("Meta+Shift+Space", js)
        self.assertIn("saved[key]", js)
        self.assertIn("restoreAll", js)
        self.assertIn("dwindle", js)
        self.assertIn('"Meta+" + key', js)
        self.assertIn("desktopKeys", js)
        meta = (
            ROOT / "archiso/airootfs/usr/share/kwin/scripts/synapseostile"
            / "metadata.json"
        ).read_text(encoding="utf-8")
        self.assertIn('"Id": "synapseostile"', meta)
        for rel in (
            "archiso/airootfs/etc/xdg/kwinrc",
            "archiso/airootfs/etc/skel/.config/kwinrc",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("synapseostileEnabled=true", text, rel)
            self.assertIn("Number=10", text, rel)
        shortcuts = (
            ROOT / "archiso/airootfs/etc/xdg/kglobalshortcutsrc"
        ).read_text(encoding="utf-8")
        self.assertIn("activate task manager entry 1=none,Meta+1", shortcuts)
        self.assertIn("toggle tiling", (
            ROOT / "archiso/airootfs/usr/bin/synapseos"
        ).read_text(encoding="utf-8"))
        toggle = (
            ROOT / "archiso/airootfs/usr/share/synapseos/bin/synapseos-toggle"
        ).read_text(encoding="utf-8")
        self.assertIn("Toggle SynapseOS Hyprland mode", toggle)
        menu = (
            ROOT / "archiso/airootfs/usr/share/synapseos/bin/synapseos-menu"
        ).read_text(encoding="utf-8")
        self.assertIn("Hyprland tiling", menu)
        keys = (
            ROOT / "archiso/airootfs/usr/share/synapseos/keybindings.txt"
        ).read_text(encoding="utf-8")
        self.assertIn("Super + Shift + Space", keys)

    def test_calamares_branding_is_one_mark(self) -> None:
        desc = (
            ROOT / "archiso/airootfs/etc/calamares/branding/synapseos/branding.desc"
        ).read_text(encoding="utf-8")
        self.assertNotIn("welcome.png", desc)
        self.assertNotIn("banner.png", desc)
        self.assertIn("productLogo: \"logo.png\"", desc)
        welcome = (
            ROOT / "archiso/airootfs/etc/calamares/modules/welcome.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("showSupportUrl: false", welcome)


if __name__ == "__main__":
    unittest.main()

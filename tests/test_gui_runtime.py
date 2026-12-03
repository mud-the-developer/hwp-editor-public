"""Exercises the GUI's ownership and ABI boundaries without starting Paseo or OMP."""

import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hwp_gui_runtime as runtime


def _package(root, package, version, command, entry):
    script = root / entry
    script.parent.mkdir(parents=True)
    script.write_text("not executed", encoding="utf-8")
    script.chmod(0o700)
    manifest = root / "package.json"
    manifest.write_text(json.dumps({"name": package, "version": version, "bin": {command: entry}}), encoding="utf-8")
    return manifest, script


def _frame(serial, **reply):
    return json.dumps({"id": serial, **reply}).encode() + b"\n"


def _connected(**changes):
    return {**runtime._offline_state(), "connected": True, "phase": "ready", "models": ["omp/model"],
            "sessionId": "session", "chatRevision": "session:0", **changes}


class RuntimeConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_windows_npm_shims_resolve_data_not_batch_commands(self):
        (self.root / "paseo.cmd").write_text("do not run %*", encoding="utf-8")
        (self.root / "omp.cmd").write_text("do not run %*", encoding="utf-8")
        bun = self.root / "bun.exe"
        bun.write_bytes(b"not executed")
        for name in ("paseo.cmd", "omp.cmd", "bun.exe"):
            (self.root / name).chmod(0o700)
        deps = self.root / "node_modules"
        paseo_manifest, _ = _package(deps / "@getpaseo/cli", "@getpaseo/cli", "0.18.2", "paseo", "bin/paseo")
        _, omp_main = _package(deps / "@oh-my-pi/pi-coding-agent", "@oh-my-pi/pi-coding-agent",
                               "19.2.1", "omp", "dist/cli.js")
        self.assertEqual(runtime._paseo_manifest([self.root], windows=True), paseo_manifest)
        self.assertEqual(runtime._omp_prefix([self.root], windows=True), [str(bun), "--no-env-file", str(omp_main)])
        standalone = self.root / "omp.exe"
        standalone.write_bytes(b"not executed")
        standalone.chmod(0o700)
        self.assertEqual(runtime._omp_prefix([self.root], windows=True), [str(standalone)])

    @unittest.skipIf(os.name == "nt", "POSIX npm symlink")
    def test_posix_paseo_symlink_must_target_the_pinned_manifest_entry(self):
        directory = self.root / "prefix/bin"
        directory.mkdir(parents=True)
        manifest, entry = _package(self.root / "prefix/lib/node_modules/@getpaseo/cli", "@getpaseo/cli", "0.18.2",
                                   "paseo", "bin/paseo")
        launcher = directory / "paseo"
        launcher.symlink_to(os.path.relpath(entry, directory))
        self.assertEqual(runtime._paseo_manifest([directory], windows=False), manifest)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for replacement in ({"version": "0.18.3"}, {"name": "foreign"}, {"bin": {"paseo": "../untrusted"}}):
            with self.subTest(replacement=replacement):
                manifest.write_text(json.dumps({**data, **replacement}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "@getpaseo/cli@0.18.2"):
                    runtime._paseo_manifest([directory], windows=False)

    @unittest.skipIf(os.name == "nt", "POSIX OMP symlink")
    def test_posix_omp_npm_entry_uses_bun_without_workspace_env_discovery(self):
        _, entry = _package(self.root / "node_modules/@oh-my-pi/pi-coding-agent",
                            "@oh-my-pi/pi-coding-agent", "19.2.1", "omp", "dist/cli.js")
        bun = self.root / "bun"
        bun.write_bytes(b"not executed")
        bun.chmod(0o700)
        launcher = self.root / "omp"
        launcher.symlink_to(entry.relative_to(self.root))
        self.assertEqual(runtime._omp_prefix([self.root], windows=False), [str(bun), "--no-env-file", str(entry)])

    def test_owned_launch_argv_config_and_history_survive_shutdown(self):
        launch = self.root / "launch"
        launch.mkdir(mode=0o700)
        program = Mock(stdin=io.BytesIO())
        pipe = Mock()
        endpoint = "unix:///private/p.sock"
        node, manifest = self.root / "node", self.root / "package.json"
        repo = runtime.resource_root()
        chat = runtime.ChatRuntime()
        with (patch.object(runtime, "_new_launch", return_value=(launch, endpoint)),
              patch.object(runtime.Path, "home", return_value=self.root),
              patch.object(runtime, "_path_dirs", return_value=[self.root]),
              patch.object(runtime, "_on_path", return_value=node),
              patch.object(runtime, "_paseo_manifest", return_value=manifest),
              patch.object(runtime, "_omp_prefix", return_value=[str(self.root / "omp")]),
              patch.object(runtime, "_verify_omp") as verify,
              patch.object(runtime, "_wait_until_ready") as ready,
              patch.object(runtime.subprocess, "Popen", side_effect=[program, Mock()]) as spawn,
              patch.object(runtime, "_BridgePipe", return_value=pipe)):
            chat._start(self.root)
        ready.assert_called_once_with(program, launch)
        self.assertNotIn(runtime.PASSWORD_ENV, verify.call_args.args[1])
        one, two = spawn.call_args_list
        self.assertEqual(two.args[0], [str(node), str(repo / "scripts/hwp_paseo_bridge.mjs"),
                                      str(manifest), endpoint, str(self.root)])
        secret = one.kwargs["env"][runtime.PASSWORD_ENV]
        self.assertEqual(two.kwargs["env"][runtime.PASSWORD_ENV], secret)
        self.assertEqual(one.kwargs["env"]["PASEO_HOME"], str(launch))
        self.assertNotIn("PASEO_HOME", two.kwargs["env"])
        self.assertNotIn(secret, repr(one.args) + repr(two.args))
        self.assertFalse(one.kwargs.get("shell", False) or two.kwargs.get("shell", False))
        serialized = (launch / "config.json").read_text(encoding="utf-8")
        self.assertNotIn(secret, serialized)
        self.assertEqual(json.loads(serialized)["agents"]["providers"]["omp"]["env"]["HWP_STUDIO_WORKSPACE"], str(self.root))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((launch / "config.json").stat().st_mode), 0o600)
        history = launch / "sessions" / "preserved.jsonl"
        history.write_text("history", encoding="utf-8")
        chat.close()
        self.assertTrue(program.stdin.closed)
        pipe.close.assert_called_once_with()
        self.assertEqual(history.read_text(encoding="utf-8"), "history")

    def test_windows_named_pipe_unrelated_to_temp_path(self):
        with (patch.object(runtime.tempfile, "gettempdir", return_value=str(self.root)),
              patch.object(runtime.secrets, "token_hex", return_value="a" * 32)):
            launch, endpoint = runtime._new_launch(windows=True)
        self.assertEqual(launch, self.root / ("hwp-gui-" + "a" * 32))
        self.assertEqual(endpoint, "\\\\.\\pipe\\hwp-gui-" + "a" * 32)
        self.assertTrue(launch.is_dir())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(launch.stat().st_mode), 0o700)

    @unittest.skipIf(os.name == "nt", "POSIX permission modes and symlink admission")
    def test_existing_shared_or_linked_profile_is_not_changed(self):
        directory = self.root / "open"
        directory.mkdir()
        directory.chmod(0o755)
        with self.assertRaises(ValueError):
            runtime._make_private(directory, existing=True)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o755)
        directory.chmod(0o700)
        link = self.root / "private-link"
        link.symlink_to(directory, target_is_directory=True)
        with self.assertRaises(ValueError):
            runtime._make_private(link, existing=True)
        self.assertTrue(link.is_symlink())

    def test_exact_config_disables_unrelated_features_and_pins_hwp_tool(self):
        home = self.root / "omp dir"
        workspace = self.root / "작업 폴더"
        executable = self.root / "my venv" / "bin/python"
        if os.name != "nt":
            executable.parent.mkdir(parents=True)
            executable.symlink_to(sys.executable)
        with patch.object(runtime.sys, "executable", str(executable)):
            config = runtime._config("unix:///private/p.sock", self.root, ["omp"], {"HOME": str(home)},
                                     self.root, workspace)
        daemon = config["daemon"]
        self.assertEqual(daemon["listen"], "unix:///private/p.sock")
        self.assertEqual(daemon["mcp"], {"enabled": False, "injectIntoAgents": False})
        self.assertEqual(daemon["relay"], {"enabled": False})
        self.assertEqual(daemon["usage"], {"enabled": False})
        self.assertEqual(daemon["browserTools"], {"enabled": False})
        self.assertIn("hwpx_edit", daemon["appendSystemPrompt"])
        self.assertIn("셸·ZIP/XML", daemon["appendSystemPrompt"])
        self.assertEqual({name for name, feature in config["features"].items() if not feature["enabled"]},
                         {"webUi", "dictation", "voiceMode"})
        self.assertFalse(config["pluginsEnabled"])
        agents = config["agents"]
        self.assertFalse(agents["resumeOnStartup"])
        self.assertEqual(agents["metadataGeneration"], {"providers": []})
        self.assertEqual({name for name, provider in agents["providers"].items() if provider["enabled"]}, {"omp"})
        omp = agents["providers"]["omp"]
        self.assertEqual(omp["command"][:3], ["omp", "--profile", "hwp-report"])
        self.assertIn("--no-skills", omp["command"])
        self.assertIn(str(self.root / "scripts/hwp_studio_hwpx_edit.mjs"), omp["command"])
        self.assertEqual(omp["env"]["HOME"], str(home))
        self.assertEqual(omp["env"]["HWP_STUDIO_WORKSPACE"], str(workspace))
        self.assertNotIn(runtime.PASSWORD_ENV, omp["env"])
        self.assertEqual(json.loads(omp["env"]["HWP_STUDIO_HWPX_CLI"]),
                         [str(executable), "-I", "-B", "-X", "utf8",
                          str(self.root / ".agents/skills/hwpx-edit/scripts/hwp_cli.py"),
                          "--editor-root", str(self.root)])
        self.assertEqual(omp["paseoTools"], {"enabled": False})
        self.assertEqual(omp["options"]["sessionDir"], str(self.root / "sessions"))

    def test_environment_uses_absolute_path_and_drops_credentials_and_injection(self):
        path = os.pathsep.join(("", ".", "./fake", str(self.root), "relative/tools"))
        dirs = runtime._path_dirs(path, windows=False)
        clean = runtime._clean_env({"PATH": path, "HOME": "/personal", "NODE_OPTIONS": "evil",
                                    "PASEO_HOME": "/foreign", "PASEO_PASSWORD": "secret",
                                    "ANTHROPIC_API_KEY": "secret", "OPENAI_API_KEY": "secret",
                                    "HWP_GUI_PASEO_PASSWORD": "foreign", "OMP_PROFILE": "private",
                                    "XDG_CONFIG_HOME": "/custom", "SHELL": "/bin/bad", "LANG": "ko_KR"}, dirs)
        self.assertEqual(clean, {"PATH": str(self.root), "LANG": "ko_KR"})


class RuntimeProtocolTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent
        self.chat = runtime.ChatRuntime()
        daemon = Mock()
        daemon.poll.return_value = None
        bridge = Mock()
        bridge.process.poll.return_value = None
        self.daemon = daemon
        self.bridge = bridge

    def _launch(self, _root):
        self.chat._daemon, self.chat._bridge = self.daemon, self.bridge

    def _connect(self):
        self.bridge.exchange.return_value = _frame(1, result=_connected())
        with patch.object(self.chat, "_start", side_effect=self._launch) as start:
            self.assertEqual(self.chat.request("connect", {}, self.root), _connected())
        start.assert_called_once_with(self.root)

    def test_offline_operations_never_start_or_send(self):
        with patch.object(self.chat, "_start") as start:
            self.assertFalse(self.chat.bound)
            self.assertEqual(self.chat.request("state", {}, None), runtime._offline_state())
            with self.assertRaises(ValueError):
                self.chat.request("disconnect", {"chatRevision": "previous:0"}, self.root)
            with self.assertRaises(ValueError):
                self.chat.request("send", {"chatRevision": "previous:0", "text": "문장", "model": "model"}, self.root)
            with self.assertRaises(ValueError):
                self.chat.request("connect", {}, None)
            with self.assertRaises(ValueError):
                self.chat.request("connect", {"address": "tcp://foreign"}, self.root)
        start.assert_not_called()

    def test_native_questions_survive_transport_but_extra_private_fields_do_not(self):
        question = {"key": "q0", "title": "대상을 선택하세요", "options": [{"id": "o0", "label": "본문"}],
                    "multiple": False, "freeText": False}
        card = {"id": "r1", "title": "선택", "detail": "", "choices": [], "questions": [question]}
        state = _connected(phase="permission", permissions=[card])
        self.assertEqual(runtime._decode_reply(_frame(2, result=state), 2), (state, None))
        question["raw"] = "not public"
        with self.assertRaises(runtime._TransportLost):
            runtime._decode_reply(_frame(2, result=state), 2)

    def test_workspace_binding_form_answer_and_only_owned_disconnect(self):
        self._connect()
        self.assertTrue(self.chat.bound)
        with self.assertRaisesRegex(ValueError, "작업 폴더"):
            self.chat.request("state", {}, self.root.parent)
        params = {"chatRevision": "session:1", "requestId": "id", "answers": {"q0": {"text": "좋아요"}, "q1": ["o0", "o1"]}}
        self.bridge.exchange.return_value = _frame(2, result=_connected(phase="running"))
        self.assertEqual(self.chat.request("permission", params, self.root)["phase"], "running")
        data, timeout = self.bridge.exchange.call_args.args
        self.assertEqual(json.loads(data), {"id": 2, "method": "permission", "params": params})
        self.assertEqual(timeout, runtime._TIMEOUTS["permission"])
        self.bridge.exchange.return_value = _frame(3, error="처리 중입니다.")
        with self.assertRaisesRegex(ValueError, "처리 중"):
            self.chat.request("disconnect", {"chatRevision": "session:1"}, self.root)
        self.bridge.close.assert_not_called()
        self.daemon.stdin.close.assert_not_called()
        self.assertTrue(self.chat.bound)
        self.bridge.exchange.return_value = _frame(4, result=runtime._offline_state())
        self.assertEqual(self.chat.request("disconnect", {"chatRevision": "session:2"}, self.root)["phase"], "offline")
        self.bridge.close.assert_called_once_with()
        self.daemon.stdin.close.assert_called_once()
        self.daemon.wait.assert_called_once()
        self.assertFalse(self.chat.bound)

    def test_uncertain_send_fail_closed_and_never_sent_again(self):
        self._connect()
        self.bridge.exchange.side_effect = runtime._TransportLost
        revision = {"chatRevision": "session:0"}
        params = {**revision, "text": "작업 요청", "model": "omp/model"}
        for method, payload in (("send", params), ("state", {}), ("send", params), ("connect", {}), ("disconnect", revision)):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "자동 재시도하지 않았습니다"):
                self.chat.request(method, payload, self.root)
        self.assertEqual(self.bridge.exchange.call_count, 2)  # connect and exactly one send
        self.bridge.close.assert_not_called()
        self.daemon.stdin.close.assert_not_called()
        self.assertTrue(self.chat.bound)  # not cleared as an idle or confirmed disconnect
        self.chat.close()
        self.assertFalse(self.chat.bound)

    def test_failed_connect_cleanup_cannot_be_overwritten_by_another_launch(self):
        self.bridge.exchange.return_value = _frame(1, error="설치 확인")
        self.bridge.close.side_effect = OSError
        with patch.object(self.chat, "_start", side_effect=self._launch) as start:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "자동 재시도하지 않았습니다"):
                    self.chat.request("connect", {}, self.root)
        start.assert_called_once_with(self.root)
        self.assertTrue(self.chat.bound)
        self.bridge.close.side_effect = None
        self.chat.close()
        self.assertFalse(self.chat.bound)

    def test_oversize_input_never_crosses_pipe(self):
        self._connect()
        with self.assertRaisesRegex(ValueError, "크기"):
            self.chat.request("send", {"chatRevision": "session:0", "text": "가" * runtime._REQUEST_LIMIT, "model": "m"}, self.root)
        self.bridge.exchange.assert_called_once()
        self.assertTrue(self.chat.bound)

    def test_invalid_duplicate_unsolicited_and_leaky_replies_are_invalid_transport(self):
        for bad in (b"", b"{not JSON}\n", b'{"id":1,"id":1,"error":"secret"}\n',
                    b'{"id":true,"error":"not an integer"}\n', _frame(3, result=_connected()),
                    _frame(1, result=_connected(reasoning="private")), _frame(1, error="x" * 1025),
                    _frame(1, result=_connected(messages=[{"role": "reasoning", "text": "private"}])),
                    _frame(1, result=_connected())[:-1]):
            with self.assertRaises(runtime._TransportLost):
                runtime._decode_reply(bad, 1)
        self.assertEqual(runtime._decode_reply(_frame(1, result=_connected()), 1), (_connected(), None))

    def test_stdio_pump_reads_binary_json_lines_and_reaps_on_close(self):
        seen = []

        class Input(io.BytesIO):
            def flush(self):
                seen.append(self.getvalue())
                super().flush()

        output = _frame(1, result=_connected())
        process = SimpleNamespace(stdin=Input(), stdout=io.BytesIO(output), wait=Mock())
        pipe = runtime._BridgePipe(process)
        self.assertEqual(pipe.exchange(b'{"id":1}\n', 1), output)
        pipe.close()
        self.assertEqual(seen, [b'{"id":1}\n'])
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdout.closed)

    def test_version_check_never_invokes_shell_or_starts_provider_session(self):
        with patch.object(runtime.subprocess, "run", return_value=SimpleNamespace(stdout=b"omp/19.2.1\n")) as run:
            runtime._verify_omp(["/trusted/omp"], {"PATH": "/trusted"}, self.root)
        self.assertEqual(run.call_args.args[0], ["/trusted/omp", "--version"])
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertGreater(run.call_args.kwargs["timeout"], 0)
        self.assertFalse(run.call_args.kwargs.get("shell", False))
        with patch.object(runtime.subprocess, "run", return_value=SimpleNamespace(stdout=b"20.0.0\n")):
            with self.assertRaisesRegex(ValueError, "19.2.1"):
                runtime._verify_omp(["/trusted/omp"], {}, self.root)


if __name__ == "__main__":
    unittest.main()

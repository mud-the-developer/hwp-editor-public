"""Own the source GUI's Paseo daemon and its one stdio adapter."""

import json
import os
from pathlib import Path
import queue
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time

from hwp_omp_tui import HWPX_GUIDANCE, PROFILE, PROJECT_GUIDANCE, VERSION as OMP_VERSION
from hwp_resources import resource_root

PASEO_VERSION = "0.18.2"
OMP_HOME_NAME = ".hwpreview-gui-omp"
PASSWORD_ENV = "HWP_GUI_PASEO_PASSWORD"
INSTALL_PASEO = f"npm install -g @getpaseo/cli@{PASEO_VERSION}"
_REQUEST_LIMIT = 128 * 1024
_REPLY_LIMIT = 8 * 1024 * 1024
_TIMEOUTS = {"connect": 45, "send": 40, "state": 12, "cancel": 12, "permission": 12, "disconnect": 12}
_OFFLINE = "먼저 현재 작업 폴더에서 AI 연결을 선택하세요."
_LOST = ("AI 명령의 완료 상태를 확인할 수 없습니다. 자동 재시도하지 않았습니다. "
         "작업 파일과 실행 결과를 확인한 뒤 앱을 다시 시작하세요.")
_START_FAILED = "전용 Paseo를 시작하지 못했습니다. Node.js 및 `" + INSTALL_PASEO + "` 설치를 확인하세요."
_OMP_REQUIRED = f"PATH에 oh-my-pi (OMP) {OMP_VERSION} 설치가 필요합니다."
_OMP_SCRIPT_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")
_HWPX_HELPER = ".agents/skills/hwpx-edit/scripts/hwp_cli.py"
_HWPX_EXTENSION = "scripts/hwp_studio_hwpx_edit.mjs"
_OS_ENV = frozenset({"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
                     "USER", "USERNAME", "LOGNAME", "LANG", "LANGUAGE", "TZ",
                     "TERM", "COLORTERM"})

# Use the installed CLI's public @getpaseo/server entry. Unlike `paseo daemon run`,
# this doesn't acquire a global instance or restart the worker after failure.
# Stock Windows named pipes do not have an owner-only DACL. Authenticate even
# on a local pipe/socket, and put only a salted hash in the private daemon config.
_DAEMON = r"""
import { once } from 'node:events';
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
const password = process.env.HWP_GUI_PASEO_PASSWORD;
delete process.env.HWP_GUI_PASEO_PASSWORD;
if (!password) throw new Error('Missing owned capability');
const closed = once(process.stdin, 'end');
process.stdin.resume();
const entry = pathToFileURL(createRequire(process.argv[1]).resolve('@getpaseo/server'));
const pkg = JSON.parse(readFileSync(new URL('../../../package.json', entry), 'utf8'));
if (pkg.name !== '@getpaseo/server' || pkg.version !== '0.18.2') throw new Error('Wrong server package');
const { createPaseoDaemon, createRootLogger, hashDaemonPassword, loadConfig } = await import(entry.href);
const home = process.env.PASEO_HOME;
const configPath = join(home, 'config.json');
const persisted = JSON.parse(readFileSync(configPath, 'utf8'));
persisted.daemon.auth = { password: hashDaemonPassword(password) };
writeFileSync(configPath, JSON.stringify(persisted), 'utf8');
const config = loadConfig(home);
const logger = createRootLogger({ log: config.log }, { paseoHome: home, file: false });
logger.level = 'silent';
const daemon = await createPaseoDaemon(config, logger);
await daemon.start();
writeFileSync(join(home, 'ready'), '', { flag: 'wx', mode: 0o600 });
await closed;
await daemon.stop({ keepTerminals: false });
"""


def _path_dirs(path, *, windows):
    # Drop empty/relative entries: Windows must not search the document cwd or
    # auto-execute a command shim discovered there, even on older Python.
    return [item for raw in path.split(os.pathsep)
            if (item := Path(raw.strip('"') if windows else raw)).is_absolute()]


def _on_path(dirs, names):
    for directory in dirs:
        for name in names:
            path = directory / name
            if path.is_file() and os.access(path, os.X_OK):
                return path
    return None


def _manifest(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(64 * 1024 + 1)
        if len(raw) <= 64 * 1024:
            value = json.loads(raw)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _package_bin(directory, package, name):
    try:
        manifest = (directory / "package.json").resolve(strict=True)
        value = _manifest(manifest)
        bins = value.get("bin")
        entry = bins.get(name) if isinstance(bins, dict) else bins
        if value.get("name") != package or not isinstance(entry, str):
            return None
        binary = (manifest.parent / entry).resolve(strict=True)
        if manifest.parent in binary.parents and binary.is_file():
            return manifest, binary, value.get("version")
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _shim_packages(shim, scope, name):
    # npm global prefix on Windows, and the usual node_modules/.bin layout.
    yield shim.parent / "node_modules" / scope / name
    if shim.parent.name.lower() == ".bin":
        yield shim.parent.parent / scope / name


def _paseo_manifest(dirs, *, windows):
    launcher = _on_path(dirs, ("paseo.cmd", "paseo") if windows else ("paseo",))
    if launcher is not None:
        shim = windows and launcher.suffix.lower() == ".cmd"
        target = None if shim else launcher.resolve(strict=True)
        # npm links directly to the declared bin on POSIX.
        candidates = (_shim_packages(launcher, "@getpaseo", "cli") if target is None
                      else (target.parent.parent,))
        for candidate in candidates:
            found = _package_bin(candidate, "@getpaseo/cli", "paseo")
            if found and found[2] == PASEO_VERSION and (target is None or found[1] == target):
                return found[0]
    raise ValueError(f"PATH에서 Paseo {PASEO_VERSION} 설치를 찾지 못했습니다. `{INSTALL_PASEO}`를 실행하세요.")


def _omp_prefix(dirs, *, windows):
    launcher = _on_path(dirs, ("omp.exe", "omp.cmd") if windows else ("omp",))
    if launcher is None:
        raise ValueError(_OMP_REQUIRED)
    shim = windows and launcher.suffix.lower() == ".cmd"
    target = None if shim else launcher.resolve(strict=True)
    if target is not None and target.suffix.lower() not in _OMP_SCRIPT_SUFFIXES:
        return [str(launcher)]
    candidates = (_shim_packages(launcher, "@oh-my-pi", "pi-coding-agent") if target is None
                  else (target.parent.parent,))
    bun = _on_path(dirs, ("bun.exe",) if windows else ("bun",))
    if bun is not None:
        for candidate in candidates:
            found = _package_bin(candidate, "@oh-my-pi/pi-coding-agent", "omp")
            if (found and found[2] == OMP_VERSION and found[1].suffix.lower() in _OMP_SCRIPT_SUFFIXES and
                    (target is None or target == found[1])):
                # Don't execute the npm shim or have Bun load a document
                # workspace's .env merely to enumerate installed models.
                return [str(bun), "--no-env-file", str(found[1])]
    raise ValueError(_OMP_REQUIRED + " npm 설치를 사용한다면 PATH에 Bun도 추가하세요.")


def _make_private(path, *, existing=False):
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        if not existing:
            raise
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
        raise ValueError("AI 전용 디렉터리는 현재 계정만 접근하는 일반 디렉터리여야 합니다.")
    return path


def _new_launch(*, windows):
    identifier = "hwp-gui-" + secrets.token_hex(16)
    # Darwin has a 104-byte sockaddr_un even when TMPDIR is much longer.
    base = Path(tempfile.gettempdir()) if windows else Path("/tmp")
    launch = _make_private(base / identifier)
    endpoint = "\\\\.\\pipe\\" + identifier if windows else f"unix://{launch / 'p.sock'}"
    return launch, endpoint


def _home_env(home, *, windows):
    result = {"HOME": str(home)}
    if windows:
        local = _make_private(home / "Local", existing=True)
        roaming = _make_private(home / "Roaming", existing=True)
        result.update(USERPROFILE=str(home), LOCALAPPDATA=str(local), APPDATA=str(roaming))
    return result


def _clean_env(source, dirs):
    # Use an allowlist rather than trying to list every provider's API keys,
    # runtime injection variables, and personal PASEO_*, OMP_*, XDG_* settings.
    env = {key: value for key, value in source.items() if key.upper() in _OS_ENV or key.startswith("LC_")}
    env["PATH"] = os.pathsep.join(map(str, dirs))
    return env


def _hwpx_argv(repo):
    # Absolute but NOT resolved: resolving a POSIX venv's executable symlink
    # selects a different Python environment.
    return [os.path.abspath(sys.executable), "-I", "-B", "-X", "utf8",
            str(repo / _HWPX_HELPER), "--editor-root", str(repo)]


def _config(endpoint, launch, omp, omp_env, repo, workspace):
    extension = repo / _HWPX_EXTENSION
    sessions = launch / "sessions"
    providers: dict[str, dict] = {
        name: {"enabled": False} for name in ("claude", "codex", "copilot", "opencode", "pi")
    }
    providers["omp"] = {
        "enabled": True,
        "command": [*omp, "--profile", PROFILE, "--no-title", "--no-skills", "--no-prewalk",
                    "--no-extensions", "--extension", str(extension), "--session-dir", str(sessions)],
        "env": {**omp_env, "OMP_PROFILE": PROFILE, "HWP_STUDIO_WORKSPACE": str(workspace),
                "HWP_STUDIO_HWPX_CLI": json.dumps(_hwpx_argv(repo), ensure_ascii=False)},
        "options": {"sessionDir": str(sessions)},
        "paseoTools": {"enabled": False},
    }
    return {
        "version": 1,
        "daemon": {"listen": endpoint, "relay": {"enabled": False}, "usage": {"enabled": False},
                   "mcp": {"enabled": False, "injectIntoAgents": False}, "browserTools": {"enabled": False},
                   "enableTerminalAgentHooks": False, "autoArchiveAfterMerge": False,
                   "cors": {"allowedOrigins": []}, "serviceProxy": {"enabled": False},
                   "appendSystemPrompt": PROJECT_GUIDANCE + HWPX_GUIDANCE},
        "features": {name: {"enabled": False} for name in ("webUi", "dictation", "voiceMode")},
        "agents": {"providers": providers, "idleRuntimeCleanup": False, "resumeOnStartup": False,
                   "metadataGeneration": {"providers": []}, "catalogRefreshTimeoutMs": 25_000},
        "pluginsEnabled": False,
    }


def _create_flags():
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}


def _verify_omp(prefix, env, cwd):
    # No model/prompt is involved. For native binaries and Bun shims this is
    # the only reliable version, and it runs only on an explicit Connect.
    try:
        version = subprocess.run([*prefix, "--version"], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=6, check=True, **_create_flags()).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError(_OMP_REQUIRED + " `omp --version`으로 설치를 확인하세요.") from None
    if not re.fullmatch(rb"(?:omp(?:/|\s+))?v?" + re.escape(OMP_VERSION.encode()), version.strip(), re.IGNORECASE):
        raise ValueError(_OMP_REQUIRED + " `omp --version`으로 설치를 확인하세요.")


def _wait_until_ready(daemon, launch):
    deadline = time.monotonic() + 15
    while daemon.poll() is None and time.monotonic() < deadline:
        if (launch / "ready").is_file():
            return
        time.sleep(0.05)
    raise ValueError(_START_FAILED)


def _stop(process, grace):
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError("전용 프로세스의 정상 종료를 확인하지 못했습니다. 실행 자료를 보존하며 강제 종료하지 않습니다.") from error


class _TransportLost(Exception):
    pass


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _record(value, names):
    return isinstance(value, dict) and value.keys() == set(names.split())


def _strings(value, names):
    return all(isinstance(value[key], str) for key in names.split())


def _choices(value):
    return isinstance(value, list) and all(_record(c, "id label") and _strings(c, "id label") for c in value)


def _permission_card(item):
    if not (_record(item, "id title detail choices") or _record(item, "id title detail choices questions")):
        return False
    questions = item.get("questions", [])
    return (_strings(item, "id title detail") and _choices(item["choices"]) and isinstance(questions, list)
            and all(_record(q, "key title options multiple freeText") and _strings(q, "key title")
                    and _choices(q["options"]) and type(q["multiple"]) is bool and type(q["freeText"]) is bool
                    for q in questions))


def _valid_state(value):
    if not (_record(value, "connected phase sessionId chatRevision models model messages permissions error") and
            type(value["connected"]) is bool and _strings(value, "phase sessionId chatRevision model error") and
            (not value["connected"] or (value["sessionId"] and value["chatRevision"])) and
            value["phase"] in ("offline", "ready", "running", "idle", "permission", "stopping", "error") and
            all(isinstance(value[name], list) for name in ("models", "messages", "permissions"))):
        return False
    return (all(isinstance(model, str) for model in value["models"]) and
            all(_record(item, "role text") and _strings(item, "role text") and
                item["role"] in ("user", "assistant", "tool", "error") for item in value["messages"]) and
            all(_permission_card(item) for item in value["permissions"]))


def _decode_reply(line, serial):
    if not line.endswith(b"\n") or len(line) > _REPLY_LIMIT:
        raise _TransportLost
    try:
        response = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object)
        if (isinstance(response, dict) and type(response.get("id")) is int and response["id"] == serial):
            if _record(response, "id result") and _valid_state(response["result"]):
                return response["result"], None
            if _record(response, "id error") and isinstance(response["error"], str) and 0 < len(response["error"]) <= 1024:
                return None, response["error"]
    except (UnicodeError, ValueError, RecursionError):
        pass
    raise _TransportLost


class _BridgePipe:
    def __init__(self, process):
        self.process = process
        self.requests = queue.Queue(maxsize=1)
        self.replies = queue.Queue(maxsize=1)
        self.thread = threading.Thread(target=self._pump, name="HWP-Paseo-stdio", daemon=True)
        self.thread.start()

    def _pump(self):
        # A pump also makes blocked writes time out; select() on Windows can't
        # select anonymous subprocess pipes. No stderr or provider logs cross it.
        stdin, stdout = self.process.stdin, self.process.stdout
        assert stdin is not None and stdout is not None
        try:
            while (line := self.requests.get()) is not None:
                try:
                    stdin.write(line)
                    stdin.flush()
                    reply = stdout.readline(_REPLY_LIMIT + 1)
                except (OSError, ValueError):
                    reply = b""
                self.replies.put(reply)
                if not reply.endswith(b"\n") or len(reply) > _REPLY_LIMIT:
                    return
        finally:
            for stream in (stdin, stdout):
                try:
                    stream.close()
                except OSError:
                    pass

    def exchange(self, line, timeout):
        try:
            self.requests.put_nowait(line)
            return self.replies.get(timeout=timeout)
        except (queue.Empty, queue.Full):
            raise _TransportLost from None

    def close(self):
        # Let the pump close stdin on confirmed paths. On a blocked write/read
        # never close a Python buffered stream from a second thread holding it.
        try:
            self.requests.put_nowait(None)
        except queue.Full:
            pass
        _stop(self.process, 3)
        self.thread.join(timeout=0.25)


def _offline_state():
    return {"connected": False, "phase": "offline", "sessionId": "", "chatRevision": "",
            "models": [], "model": "", "messages": [], "permissions": [], "error": ""}


def _check_request(method, params):
    if not isinstance(method, str) or method not in _TIMEOUTS or not isinstance(params, dict):
        raise ValueError("알 수 없는 AI 요청입니다.")
    if method in ("connect", "state"):
        valid = not params
    elif not isinstance(params.get("chatRevision"), str) or not 0 < len(params["chatRevision"]) <= 128:
        valid = False
    elif method == "send":
        valid = _record(params, "chatRevision text model") and _strings(params, "text model")
    elif method == "permission":
        valid = (_record(params, "chatRevision requestId choice") and _strings(params, "requestId choice") or
                 _record(params, "chatRevision requestId answers") and isinstance(params["requestId"], str) and
                 isinstance(params["answers"], dict))
    else:
        valid = _record(params, "chatRevision")
    if not valid:
        raise ValueError("AI 요청의 인수를 확인하세요.")


class ChatRuntime:
    def __init__(self):
        self._lock = threading.Lock()
        self._workspace = None
        self._daemon = None
        self._bridge = None
        self._serial = 0
        self._fault = False

    @property
    def bound(self):
        with self._lock:
            return self._workspace is not None or self._fault

    def _start(self, root):
        windows = os.name == "nt"
        version = sys.version_info[:3]
        if windows and (version < (3, 11, 10) or (3, 12) <= version < (3, 12, 4)):
            raise ValueError("AI 연결에는 Windows에서 Python 3.11.10, 3.12.4 또는 이후 보안 버전이 필요합니다.")
        dirs = _path_dirs(os.environ.get("PATH", ""), windows=windows)
        node = _on_path(dirs, ("node.exe",) if windows else ("node",))
        if node is None:
            raise ValueError("PATH에서 Node.js 실행 파일을 찾지 못했습니다. Node.js를 설치하세요.")
        manifest = _paseo_manifest(dirs, windows=windows)
        omp = _omp_prefix(dirs, windows=windows)
        repo = resource_root()
        adapter = repo / "scripts/hwp_paseo_bridge.mjs"
        if not adapter.is_file() or not (repo / _HWPX_HELPER).is_file() or not (repo / _HWPX_EXTENSION).is_file():
            raise ValueError("AI 연결과 HWPX 편집에는 원본 앱 소스 파일이 필요합니다.")
        launch, endpoint = _new_launch(windows=windows)
        omp_home = _make_private(Path.home() / OMP_HOME_NAME, existing=True)
        omp_env = _home_env(omp_home, windows=windows)
        home_env = _home_env(_make_private(launch / "home"), windows=windows)
        tmp = str(_make_private(launch / "tmp"))
        env = {**_clean_env(os.environ, dirs), "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp}
        _verify_omp(omp, {**env, **home_env}, launch)
        _make_private(launch / "sessions")
        config = _config(endpoint, launch, omp, omp_env, repo, root)
        config_file = os.open(launch / "config.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(config_file, "w", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False)
        child_env = {**env, **home_env, PASSWORD_ENV: secrets.token_urlsafe(32)}
        self._daemon = subprocess.Popen([str(node), "--input-type=module", "-e", _DAEMON, str(manifest)],
                                        cwd=launch, env={**child_env, "PASEO_HOME": str(launch)},
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, **_create_flags())
        _wait_until_ready(self._daemon, launch)
        bridge = subprocess.Popen([str(node), str(adapter), str(manifest), endpoint, str(root)],
                                  cwd=launch, env=child_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, **_create_flags())
        self._bridge = _BridgePipe(bridge)

    def _shutdown(self):
        # Preserve all on-disk agent/history state, even on a failed connect.
        # Never inspect or send daemon management commands to an external PID.
        try:
            if self._bridge is not None:
                self._bridge.close()
                self._bridge = None
        finally:
            if self._daemon is not None:
                if self._daemon.stdin is not None:
                    self._daemon.stdin.close()
                _stop(self._daemon, 6)
                self._daemon = None

    def _release_failed_connect(self):
        try:
            self._shutdown()
        except (OSError, subprocess.SubprocessError):
            # A later Connect must not overwrite possibly live owned handles.
            self._fault = True
            raise ValueError(_LOST) from None

    def _rpc(self, method, params):
        self._serial += 1
        try:
            line = json.dumps({"id": self._serial, "method": method, "params": params},
                              ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8") + b"\n"
        except (ValueError, TypeError, RecursionError):
            raise ValueError("AI 요청을 인코딩할 수 없습니다.") from None
        if len(line) > _REQUEST_LIMIT:
            raise ValueError("AI 요청이 허용 크기를 넘었습니다.")
        daemon, bridge = self._daemon, self._bridge
        if daemon is None or bridge is None or daemon.poll() is not None or bridge.process.poll() is not None:
            raise _TransportLost
        value, error = _decode_reply(bridge.exchange(line, _TIMEOUTS[method]), self._serial)
        if error is not None:
            raise ValueError(error)
        if method in ("connect", "disconnect") and value["connected"] != (method == "connect"):
            raise _TransportLost
        return value

    def request(self, method, params, root):
        _check_request(method, params)
        with self._lock:
            if self._fault:
                raise ValueError(_LOST)
            if self._workspace is None:
                if method == "state":
                    return _offline_state()
                if method != "connect" or root is None:
                    raise ValueError(_OFFLINE)
                if not root.is_absolute() or (os.name == "nt" and root.drive.startswith("\\\\")) or not root.is_dir():
                    raise ValueError("AI를 연결할 로컬 작업 폴더를 선택하세요.")
                try:
                    self._start(root)
                    state = self._rpc(method, params)
                except _TransportLost:
                    self._release_failed_connect()
                    raise ValueError("OMP 모델 목록 연결을 확인하지 못했습니다. 전용 OMP 프로필의 인증과 설치를 확인하세요.") from None
                except (OSError, subprocess.SubprocessError):
                    self._release_failed_connect()
                    raise ValueError(_START_FAILED) from None
                except ValueError:
                    self._release_failed_connect()
                    raise
                self._workspace = root
                return state
            if root != self._workspace:
                raise ValueError("AI가 연결된 작업 폴더와 일치하지 않습니다.")
            if method == "connect":
                raise ValueError("현재 작업 폴더에 이미 AI가 연결되어 있습니다.")
            try:
                state = self._rpc(method, params)
                if method == "disconnect":
                    self._shutdown()
                    self._workspace = None
                return state
            except (_TransportLost, OSError, subprocess.SubprocessError):
                self._fault = True
                # A lost observation isn't authority to interrupt a still-running turn.
                # No further dispatch; release owned resources on explicit launcher exit.
                raise ValueError(_LOST) from None

    def close(self):
        with self._lock:
            self._shutdown()
            self._workspace = None
            self._fault = False

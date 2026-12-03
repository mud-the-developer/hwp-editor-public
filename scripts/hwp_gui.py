"""Local HWP Studio: document/agent controls and a separate, read-only WASM origin."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import hmac
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import sys
import threading
from urllib.parse import urlsplit
import webbrowser

# Windows source launch uses -I; never load modules from the selected workspace.
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import hwp_native_payload as payload
import hwp_report_project as projects
import hwp_review as review
import hwp_workspace as documents
from hwp_gui_runtime import ChatRuntime

ROOT = SCRIPTS.parent
MAX_REQUEST = 2 * 1024 * 1024
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.wasm': 'application/wasm', '.svg': 'image/svg+xml'}


def fields(value, *names):
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError('지원하지 않는 요청 항목입니다.')


def text(value, *, limit=32768, empty=False):
    if (not isinstance(value, str) or (not empty and not value.strip()) or '\0' in value
            or len(value.encode('utf-8')) > limit):
        raise ValueError('입력 길이 또는 형식을 확인하세요.')
    return value


def relative_path(root, name):
    name = text(name)
    if (any(':' in part or part.startswith(('.', '~')) or part.endswith(('.', ' '))
            or not part for part in name.split('/')) or '\\' in name or any(ord(c) < 32 for c in name)):
        raise ValueError('작업 폴더 안의 일반 문서 이름을 사용하세요.')
    return root.joinpath(*PurePosixPath(name).parts)


def local_directory(path):
    if not path.is_absolute() or (os.name == 'nt' and path.drive.startswith('\\\\')):
        raise ValueError('이 컴퓨터의 로컬 폴더 전체 경로를 선택하세요.')
    return projects._unlinked(path)


def browse_folders(path):
    """List directory names, not documents or their contents. Never binds a workspace."""
    root = local_directory(path)
    children = []
    limited = False
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= 2048 or len(children) >= 200:
                limited = True
                break
            if entry.name.startswith(('.', '~')) or not entry.name.isprintable():
                continue
            if entry.is_dir(follow_symlinks=False) and not documents.linked(Path(entry.path)):
                children.append({'name': entry.name, 'path': entry.path})
    children.sort(key=lambda item: (item['name'].casefold(), item['name']))
    return {'path': str(root), 'parent': str(root.parent) if root != root.parent else '',
            'folders': children, 'limited': limited}


class Conflict(ValueError):
    pass


class StaleSelection(Conflict):
    pass


class Studio:
    def __init__(self, root=None):
        self.lock = threading.RLock()
        self.chat_lock = threading.Lock()
        self.chat = ChatRuntime()  # No daemon, connection or provider lookup before explicit consent.
        self.viewer_origin = ''
        self.root = None
        self.listing = []
        self.active = None
        self.snapshot = None
        self.file_stamp = None
        self.bootstrap = secrets.token_urlsafe(32)
        self.token = secrets.token_urlsafe(32)
        if root is not None:
            self.open_workspace(root)

    def exchange(self, code):
        with self.lock:
            if not self.bootstrap or not isinstance(code, str) or not code.isascii() or not hmac.compare_digest(code, self.bootstrap):
                raise PermissionError('이 창의 시작 링크가 아니거나 이미 사용했습니다.')
            self.bootstrap = None
            return {'token': self.token}

    @property
    def revision(self):
        active = self.active or {}
        binding = [str(self.root or ''), active.get('path'), active.get('sha256'), active.get('checkpoint')]
        return '"' + hashlib.sha256(json.dumps(binding).encode()).hexdigest() + '"'

    def view(self):
        return {'workspace': str(self.root or ''), 'name': self.root.name if self.root else '',
                'documents': self.listing, 'active': self.active, 'revision': self.revision,
                'viewerOrigin': self.viewer_origin, 'windows': os.name == 'nt'}

    def list_documents(self, root):
        found = documents.scan_workspace(root)
        return [{'path': d['relative_path'], 'protected': d['protected']} for d in found['documents']]

    def open_workspace(self, root):
        root = documents.work_folder(root)
        listing = self.list_documents(root)
        if root != self.root:
            self.active = self.snapshot = self.file_stamp = None
        self.root, self.listing = root, listing

    @staticmethod
    def stamp(path):
        info = projects._unlinked(path).lstat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def show(self, path, *, create=False, checkpoint=''):
        # Take the watch signature *before* reading; a later external save must not be missed.
        stamp = None if create or checkpoint else self.stamp(path)
        if checkpoint:
            result = documents.read_live_checkpoint(self.root, path, checkpoint)
            history = documents.list_live_checkpoints(self.root, path)
        else:
            result = (documents.create_blank_live_document if create else documents.open_live_document)(self.root, path)
            history = result
        self.active = {'path': path.relative_to(self.root).as_posix(), 'sha256': result['sha256'],
                       'format': path.suffix.lower()[1:], 'checkpoint': checkpoint,
                       'checkpoints': [{k: row[k] for k in ('id', 'sha256', 'created_at', 'reason')}
                                       for row in history['checkpoints']]}
        self.snapshot = Path(result['file_path'])
        self.file_stamp = stamp

    def _view_after_commit(self, path):
        try:
            self.show(path)
        except (OSError, ValueError, RuntimeError):
            # Publication has already succeeded. Only the display binding is invalid.
            self.active = self.snapshot = self.file_stamp = None
            return {**self.view(), 'refreshFailed': True}
        return self.view()

    def document_bytes(self, digest):
        with self.lock:
            if not self.active or digest != self.active['sha256']:
                raise Conflict('표시 중인 저장본이 바뀌었습니다.')
            path = self.snapshot
        raw = projects._capture(path, documents.MAX_HWPX_BYTES)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise Conflict('표시할 저장본의 해시가 다릅니다. 새로고침하세요.')
        return raw

    def require_revision(self, match):
        if match != self.revision:
            raise StaleSelection('선택한 폴더나 저장본이 바뀌었습니다. 문서함에서 목록을 새로고침하세요.')

    def dispatch(self, method, params, match=None):
        if not isinstance(method, str) or not isinstance(params, dict):
            raise ValueError('요청 형식이 올바르지 않습니다.')
        if method.startswith('agent.'):
            action = method[6:]
            if action not in ('connect', 'state', 'send', 'cancel', 'permission', 'disconnect'):
                raise ValueError('지원하지 않는 대화 요청입니다.')
            with self.chat_lock:
                with self.lock:
                    root = self.root
                    if params.get('workspace') != str(root or ''):
                        raise Conflict('대상의 작업 폴더가 바뀌었습니다. 문서함에서 목록을 새로고침하세요.')
                    if action == 'connect':
                        self.require_revision(match)
                return self.chat.request(action, {k: v for k, v in params.items() if k != 'workspace'}, root)
        if method == 'workspace.folders':
            fields(params, 'path')
            wanted = text(params['path'], empty=True)
            return browse_folders(Path(wanted) if wanted else self.root or Path.home())
        if method == 'workspace.open':
            fields(params, 'path')
            with self.chat_lock, self.lock:
                path = local_directory(Path(text(params['path'])))
                if self.chat.bound and path != self.root:
                    raise Conflict('대화를 마치고 연결을 해제한 뒤 작업 폴더를 바꾸세요.')
                self.open_workspace(path)
                return self.view()
        with self.lock:
            if method == 'state':
                fields(params)
                return self.view()
            if not self.root:
                raise ValueError('먼저 작업 폴더를 여세요.')
            if method == 'workspace.list':
                fields(params)
                self.listing = self.list_documents(self.root)
            elif method in ('document.open', 'document.new'):
                fields(params, 'path')
                self.require_revision(match)
                self.show(relative_path(self.root, params['path']), create=method == 'document.new')
                if method == 'document.new':
                    self.listing = self.list_documents(self.root)
            else:
                self.require_revision(match)
                if not self.active:
                    raise ValueError('먼저 문서를 선택하세요.')
                path = relative_path(self.root, self.active['path'])
                if method in ('document.preview', 'document.edit', 'document.restore', 'document.export', 'document.hancom'):
                    if self.active['format'] != 'hwpx':
                        raise ValueError('HWP5는 읽기 전용입니다.')
                if method in ('document.refresh', 'document.watch'):
                    fields(params)
                    if method == 'document.refresh' or (not self.active['checkpoint'] and self.stamp(path) != self.file_stamp):
                        self.show(path)
                elif method == 'document.history':
                    fields(params, 'id')
                    self.show(path, checkpoint=text(params['id'], limit=128))
                elif method == 'document.restore':
                    fields(params, 'id')
                    if not self.active['checkpoint'] or params['id'] != self.active['checkpoint']:
                        raise Conflict('현재 미리보기에서 확인한 과거 저장본만 복원할 수 있습니다.')
                    documents.restore_live_checkpoint(self.root, path, params['id'], expected_sha256=self.active['sha256'])
                    return self._view_after_commit(path)
                elif method in ('document.preview', 'document.edit'):
                    if method == 'document.preview':
                        fields(params, 'find', 'replace')
                    else:
                        fields(params, 'find', 'replace', 'candidate_sha256')
                    if self.active['checkpoint']:
                        raise Conflict('현재 작업 파일을 새로고침한 후 편집하세요.')
                    find = text(params['find'], limit=80000, empty=True)
                    replace = text(params['replace'], limit=80000, empty=True)
                    source_sha = self.active['sha256']
                    if method == 'document.preview':
                        receipt = documents.preview_live_phrase(self.root, path, find, replace, expected_sha256=source_sha)
                        receipt['path'] = self.active['path']  # Same workspace-relative identity as the rendered document.
                        return receipt
                    candidate = text(params['candidate_sha256'], limit=64)
                    if len(candidate) != 64 or any(c not in '0123456789abcdef' for c in candidate):
                        raise ValueError('확인한 변경 미리보기의 SHA-256이 필요합니다.')
                    documents.edit_live_phrase(self.root, path, find, replace, expected_sha256=source_sha,
                                               expected_result_sha256=candidate)
                    return self._view_after_commit(path)
                elif method == 'document.export':
                    fields(params, 'path')
                    dest = relative_path(self.root, params['path'])
                    documents.export_live_document(self.root, path, dest, checkpoint_id=self.active['checkpoint'],
                                                   expected_sha256=self.active['sha256'])
                    self.listing = self.list_documents(self.root)
                elif method == 'document.hancom':
                    fields(params)
                    if os.name != 'nt' or self.active['checkpoint']:
                        raise ValueError('Windows의 현재 HWPX 작업 파일에서만 한글을 열 수 있습니다.')
                    documents.open_in_hancom(self.root, path)
                else:
                    raise ValueError('지원하지 않는 문서 요청입니다.')
            return self.view()


class StudioServer(ThreadingHTTPServer):
    origin: str
    viewer: bool
    studio: Studio
    assets: dict[str, Path]
    policy: str


class Handler(review._ReviewRequestHandler):
    server: StudioServer
    server_version = 'HWP-Studio'
    sys_version = ''
    timeout = 10

    def log_message(self, format, *args):
        # Document names, bootstrap capabilities and conversation data never go to HTTP logs.
        pass

    def reply(self, code, body, mime='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', self.server.policy)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get_all('Host') == [self.server.origin.removeprefix('http://')]

    def authorized(self):
        values = self.headers.get_all('Authorization') or []
        return len(values) == 1 and values[0].isascii() and hmac.compare_digest(values[0], 'Bearer ' + self.server.studio.token)

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {'error': '허용되지 않은 호스트입니다.'})
        url = urlsplit(self.path)
        if url.scheme or url.netloc:
            return self.reply(400, {'error': '잘못된 요청 경로입니다.'})
        if url.path == '/document' and not self.server.viewer:
            if not self.authorized():
                return self.reply(401, {'error': '이 창에서 연 문서만 표시합니다.'})
            try:
                raw = self.server.studio.document_bytes(url.query.removeprefix('sha256=') if url.query.startswith('sha256=') else '')
            except (ValueError, OSError) as error:
                return self.reply(409, {'error': str(error)[:1000]})
            return self.reply(200, raw, 'application/octet-stream')
        path = self.server.assets.get(url.path)
        if path is None:
            return self.reply(404, {'error': '찾을 수 없는 화면입니다.'})
        try:
            data = path.read_bytes()
        except OSError:
            return self.reply(404, {'error': '화면 파일을 열 수 없습니다.'})
        self.reply(200, data, MIME[path.suffix])

    def do_POST(self):
        def reject(code, message):
            self.discard_rejected_body()
            self.reply(code, {'error': message})
        if (self.server.viewer or not self.valid_host() or self.headers.get_all('Origin') != [self.server.origin]
                or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'):
            return reject(403, '이 앱의 창에서만 요청할 수 있습니다.')
        if self.path not in ('/api', '/session'):
            return reject(404, '지원하지 않는 요청입니다.')
        if self.path == '/api' and not self.authorized():
            return reject(401, '이 창의 연결을 확인하세요.')
        if (self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding')
                or len(self.headers.get_all('Content-Length') or []) != 1):
            return reject(400, '길이를 지정한 JSON 요청만 사용할 수 있습니다.')
        try:
            length = int(self.headers['Content-Length'])
            if not 1 <= length <= MAX_REQUEST:
                return reject(413, '요청 크기를 확인하세요.')
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError('요청을 모두 읽지 못했습니다.')
            data = review.parse_json(raw.decode('utf-8'))
            if self.path == '/session':
                fields(data, 'code')
                result = self.server.studio.exchange(data['code'])
            else:
                fields(data, 'method', 'params')
                result = self.server.studio.dispatch(data['method'], data['params'], self.headers.get('If-Match'))
        except PermissionError as error:
            return self.reply(403, {'error': str(error)[:1000]})
        except StaleSelection as error:
            return self.reply(412, {'error': str(error)})
        except (Conflict, RuntimeError, OSError) as error:
            return self.reply(409, {'error': str(error)[:1000]})
        except (ValueError, TypeError, RecursionError) as error:
            return self.reply(400, {'error': str(error)[:1000]})
        self.reply(200, result)


@contextmanager
def serve(studio):
    """Two ephemeral loopback origins. Only the trusted app origin can exchange a capability."""
    with ExitStack() as stack:
        def close_chat():
            with studio.chat_lock:
                studio.chat.close()
        stack.callback(close_chat)
        app, viewer = [stack.enter_context(StudioServer(('127.0.0.1', 0), Handler)) for _ in range(2)]
        for server in (app, viewer):
            server.origin = f'http://127.0.0.1:{server.server_port}'
            server.viewer = server is viewer
            server.studio = studio
        studio.viewer_origin = viewer.origin
        gui = ROOT / 'gui'
        app.assets = {'/': gui / 'index.html', **{'/gui/' + name: gui / name for name in
                      ('studio.css', 'studio.js', 'preview.js', 'conversation.js')}}
        assets = ROOT / payload.RENDERER_SOURCE
        viewer.assets = {'/' + name: assets / name for name in payload.RENDERER_FILES if (assets / name).suffix in MIME}
        viewer.assets['/'] = assets / 'index.html'
        base = "default-src 'none'; base-uri 'none'; object-src 'none'; form-action 'none'; "
        app.policy = base + f"script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-src {viewer.origin}; frame-ancestors 'none'"
        viewer.policy = base + f"script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; img-src blob: data:; connect-src 'self'; frame-ancestors {app.origin}"
        for server in (app, viewer):
            threading.Thread(target=server.serve_forever, args=(0.08,), daemon=True).start()
            stack.callback(server.shutdown)
        yield app.origin


def main(argv=None):
    parser = argparse.ArgumentParser(description='HWP Studio · 로컬 문서와 OMP + Paseo 대화')
    parser.add_argument('--workspace', type=Path, help='처음 열 작업 폴더 (생략하면 화면에서 선택)')
    parser.add_argument('--no-browser', action='store_true', help='브라우저 대신 일회용 로컬 링크를 터미널에 표시')
    args = parser.parse_args(argv)
    try:
        payload.verify_renderer_dependencies(ROOT)
        studio = Studio(args.workspace.absolute() if args.workspace else None)
        with serve(studio) as origin:
            link = f'{origin}/#{studio.bootstrap}'
            if args.no_browser or not webbrowser.open(link, new=1):
                print('이 PC의 브라우저에서 여세요. 일회용 링크를 공유하지 마세요:', link, flush=True)
            print('HWP Studio · 로컬 GUI 실행 중. 종료: Ctrl+C', flush=True)
            # An indefinite lock wait does not receive Ctrl+C on older Windows Python.
            wait = threading.Event()
            while not wait.wait(0.5):
                pass
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f'HWP Studio 시작 실패: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

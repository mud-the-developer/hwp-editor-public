"""Portable Studio contracts on real loopback origins and disposable documents; no model."""
from __future__ import annotations

import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import hwp_gui as gui
from test_hwpx_edit_cli import fixture
from test_live_workspace_sync import _hwp_header_fixture


class StudioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.studio = gui.Studio(self.root)

    def test_folder_picker_only_lists_directories_without_opening_or_writing_a_document(self):
        (self.root / '회의 자료').mkdir()
        (self.root / '.private').mkdir()
        (self.root / '문서.hwpx').write_bytes(fixture())
        fresh = gui.Studio()
        result = fresh.dispatch('workspace.folders', {'path': str(self.root)})
        self.assertEqual(result['folders'], [{'path': str(self.root / '회의 자료'), 'name': '회의 자료'}])
        self.assertEqual(result['parent'], str(self.root.parent))
        self.assertIsNone(fresh.root)
        self.assertFalse((self.root / '.hwpreview').exists())

    def test_preview_edit_restore_and_export_are_bound_to_displayed_bytes(self):
        run = self.studio.dispatch
        original = run('document.new', {'path': '첫 문서.hwpx'}, self.studio.revision)
        before = self.studio.document_bytes(original['active']['sha256'])
        change = {'find': '', 'replace': '공통 화면에서 쓴 문장'}
        plan = run('document.preview', change, original['revision'])
        self.assertEqual((plan['before'], plan['after'], plan['source_sha256']), ('', change['replace'], original['active']['sha256']))
        with self.assertRaises(ValueError):
            run('document.edit', change, original['revision'])
        with self.assertRaises(ValueError):
            run('document.edit', {**change, 'replace': '확인하지 않은 문장', 'candidate_sha256': plan['sha256']}, original['revision'])
        self.assertEqual((self.root / '첫 문서.hwpx').read_bytes(), before)
        changed = run('document.edit', {**change, 'candidate_sha256': plan['sha256']}, original['revision'])
        self.assertEqual(changed['active']['sha256'], plan['sha256'])
        self.assertNotEqual(changed['active']['sha256'], original['active']['sha256'])
        with self.assertRaises(gui.Conflict):
            run('document.export', {'path': '오래된 선택.hwpx'}, original['revision'])
        self.assertFalse((self.root / '오래된 선택.hwpx').exists())
        path = self.root / '첫 문서.hwpx'
        edited = path.read_bytes()
        history = run('document.history', {'id': 'original'}, changed['revision'])
        self.assertEqual(self.studio.document_bytes(history['active']['sha256']), before)
        self.assertEqual(run('document.watch', {}, history['revision'])['active']['checkpoint'], 'original')
        self.assertEqual(path.read_bytes(), edited)
        run('document.export', {'path': '이전 사본.hwpx'}, history['revision'])
        self.assertEqual((self.root / '이전 사본.hwpx').read_bytes(), before)
        restored = run('document.restore', {'id': 'original'}, history['revision'])
        self.assertEqual(path.read_bytes(), before)
        self.assertIn(hashlib.sha256(edited).hexdigest(), [r['sha256'] for r in restored['active']['checkpoints']])

    def test_confirmed_edit_survives_failed_preview_refresh(self):
        run = self.studio.dispatch
        name = 'draft.hwpx'
        path = self.root / name
        original = run('document.new', {'path': name}, self.studio.revision)
        change = {'find': '', 'replace': '저장된 본문'}
        plan = run('document.preview', change, original['revision'])
        params = {**change, 'candidate_sha256': plan['sha256']}

        with patch.object(gui.documents, 'edit_live_phrase', wraps=gui.documents.edit_live_phrase) as commit:
            with patch.object(gui.documents, 'open_live_document', side_effect=OSError('injected read failure')) as reload:
                result = run('document.edit', params, original['revision'])
            reload.assert_called_once_with(self.root, path)
            saved = path.read_bytes()
            self.assertEqual(hashlib.sha256(saved).hexdigest(), plan['sha256'])
            self.assertIs(result['refreshFailed'], True)
            self.assertIsNone(result['active'])
            self.assertNotEqual(result['revision'], original['revision'])
            self.assertEqual(run('state', {}), {**original, 'active': None, 'revision': result['revision']})
            for digest in (original['active']['sha256'], plan['sha256']):
                with self.subTest(digest=digest), self.assertRaises(gui.Conflict):
                    self.studio.document_bytes(digest)
            with self.assertRaises(gui.StaleSelection):
                run('document.edit', params, original['revision'])
            reopened = run('document.open', {'path': result['documents'][0]['path']}, result['revision'])

        commit.assert_called_once()
        self.assertNotIn('refreshFailed', reopened)
        self.assertEqual(reopened['active']['sha256'], plan['sha256'])
        self.assertEqual(self.studio.document_bytes(plan['sha256']), saved)

    def test_confirmed_restore_survives_failed_preview_refresh(self):
        run = self.studio.dispatch
        name = 'draft.hwpx'
        path = self.root / name
        original = run('document.new', {'path': name}, self.studio.revision)
        before = path.read_bytes()
        change = {'find': '', 'replace': '복원 전 본문'}
        plan = run('document.preview', change, original['revision'])
        edited = run('document.edit', {**change, 'candidate_sha256': plan['sha256']}, original['revision'])
        selection = {'id': 'original'}
        historical = run('document.history', selection, edited['revision'])

        with patch.object(gui.documents, 'restore_live_checkpoint', wraps=gui.documents.restore_live_checkpoint) as commit:
            with patch.object(gui.documents, 'open_live_document', side_effect=RuntimeError('injected checkpoint failure')):
                result = run('document.restore', selection, historical['revision'])
            self.assertEqual(path.read_bytes(), before)
            self.assertIs(result['refreshFailed'], True)
            self.assertIsNone(result['active'])
            with self.assertRaises(gui.Conflict):
                self.studio.document_bytes(historical['active']['sha256'])
            with self.assertRaises(gui.StaleSelection):
                run('document.restore', selection, historical['revision'])
            reopened = run('document.open', {'path': result['documents'][0]['path']}, result['revision'])

        commit.assert_called_once()
        self.assertNotIn('refreshFailed', reopened)
        self.assertEqual(reopened['active']['checkpoint'], '')
        self.assertEqual(self.studio.document_bytes(reopened['active']['sha256']), before)

    def test_external_save_is_not_overwritten_under_a_stale_preview(self):
        run = self.studio.dispatch
        original = run('document.new', {'path': 'draft.hwpx'}, self.studio.revision)
        change = {'find': '', 'replace': '새 문장'}
        plan = run('document.preview', change, original['revision'])
        foreign = fixture(text='다른 창에서 저장한 내용')
        path = self.root / 'draft.hwpx'
        path.write_bytes(foreign)
        for method, args in [('document.preview', change), ('document.edit', {**change, 'candidate_sha256': plan['sha256']}),
                             ('document.export', {'path': 'copy.hwpx'})]:
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, '바뀌었'):
                run(method, args, original['revision'])
        self.assertEqual(path.read_bytes(), foreign)
        self.assertFalse((self.root / 'copy.hwpx').exists())
        current = run('document.watch', {}, original['revision'])
        self.assertEqual(current['active']['sha256'], hashlib.sha256(foreign).hexdigest())
        with self.assertRaises(gui.Conflict):
            self.studio.document_bytes(original['active']['sha256'])

    def test_stale_window_cannot_select_history_or_act_on_another_workspace(self):
        run = self.studio.dispatch
        first = run('document.new', {'path': '같은 이름.hwpx'}, self.studio.revision)
        other = self.root / '다른 폴더'
        other.mkdir()
        run('workspace.open', {'path': str(other)})
        second = run('document.new', {'path': '같은 이름.hwpx'}, self.studio.revision)
        for method, args in [('document.history', {'id': 'original'}), ('document.refresh', {}), ('document.watch', {})]:
            with self.subTest(method=method), self.assertRaises(gui.Conflict):
                run(method, args, first['revision'])
        for action in ('connect', 'state', 'send', 'cancel', 'permission', 'disconnect'):
            with self.subTest(action=action), self.assertRaises(gui.Conflict):
                run('agent.' + action, {'workspace': str(self.root)}, second['revision'])
        self.assertEqual(run('state', {})['active']['checkpoint'], '')
        self.assertFalse(run('agent.state', {'workspace': str(other)})['connected'])

    def test_read_only_binary_and_workspace_boundary(self):
        run = self.studio.dispatch
        path = self.root / '옛 문서.hwp'
        raw = _hwp_header_fixture()
        path.write_bytes(raw)
        binary = run('document.open', {'path': path.name}, self.studio.revision)
        self.assertEqual(self.studio.document_bytes(binary['active']['sha256']), raw)
        for method, params in [('document.preview', {'find': '', 'replace': 'x'}),
                               ('document.edit', {'find': '', 'replace': 'x', 'candidate_sha256': '0' * 64}),
                               ('document.restore', {'id': 'original'}), ('document.export', {'path': '사본.hwpx'})]:
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, '읽기 전용'):
                run(method, params, binary['revision'])
        for name in ('../other.hwpx', '.hwpreview/file.hwpx', 'C:/other.hwpx', 'example/blocked.hwpx', 'baseline.hwpx'):
            with self.subTest(path=name), self.assertRaises(ValueError):
                run('document.new', {'path': name}, binary['revision'])
        self.assertEqual(path.read_bytes(), raw)

    def test_document_bytes_and_control_api_are_never_served_by_viewer_origin(self):
        bootstrap = self.studio.bootstrap
        with gui.serve(self.studio) as origin:
            viewer = self.studio.viewer_origin

            def request(where, path, data=None, **headers):
                port = urlsplit(where).port
                conn = HTTPConnection('127.0.0.1', port, timeout=4)
                try:
                    if data is not None:
                        headers.setdefault('Origin', origin)
                        headers['Content-Type'] = 'application/json'
                    conn.request('GET' if data is None else 'POST', path,
                                 None if data is None else json.dumps(data).encode(), headers)
                    response = conn.getresponse()
                    return response.status, response.headers, response.read()
                finally:
                    conn.close()

            status, _, data = request(origin, '/session', {'code': bootstrap})
            self.assertEqual(status, 200)
            bearer = {'Authorization': 'Bearer ' + json.loads(data)['token']}
            self.assertEqual(request(origin, '/session', {'code': bootstrap})[0], 403)
            new = {'method': 'document.new', 'params': {'path': '로컬.hwpx'}}
            self.assertEqual(request(origin, '/api', new)[0], 401)
            for headers in ({**bearer, 'Origin': viewer}, {**bearer, 'Host': 'other.test'},
                            {**bearer, 'Sec-Fetch-Site': 'cross-site'}):
                self.assertEqual(request(origin, '/api', new, **headers)[0], 403)
            self.assertFalse((self.root / '로컬.hwpx').exists())
            self.assertEqual(request(origin, '/api', new, **bearer)[0], 412)
            status, _, data = request(origin, '/api', new, **bearer, **{'If-Match': self.studio.revision})
            self.assertEqual(status, 200)
            url = '/document?sha256=' + json.loads(data)['active']['sha256']
            self.assertEqual(request(origin, url)[0], 401)
            self.assertEqual(request(origin, url, **bearer)[2], (self.root / '로컬.hwpx').read_bytes())
            self.assertEqual(request(viewer, url, **bearer)[0], 404)
            self.assertEqual(request(viewer, '/api', new, **bearer)[0], 403)
            status, headers, _ = request(viewer, '/')
            self.assertEqual(status, 200)
            self.assertIn(f'frame-ancestors {origin}', headers['Content-Security-Policy'])


if __name__ == '__main__':
    unittest.main()

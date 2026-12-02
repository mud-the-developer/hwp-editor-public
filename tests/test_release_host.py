"""No network, registry, desktop, real installer, release or Native actions."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import release_host as host


class ReleaseHostTests(unittest.TestCase):
    def test_explicit_hold_then_foreground_install_once(self):
        sha = 'a' * 40
        c = {'git': 'git', 'repo': 'repo', 'python': 'python'}
        row = {'commit': sha, 'exe_sha256': 'b' * 64, 'kit_sha256': 'c' * 64,
               'version': '1.0.0-rc.5', 'candidate': 'build/stamp/checked-release'}
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            run = Path(folder) / sha[:12]
            stack.enter_context(patch.object(host, 'accepted', return_value=True))
            current = stack.enter_context(patch.object(host, 'current_clean_main'))
            command = stack.enter_context(patch.object(host, 'command'))
            stack.enter_context(patch.object(host, 'clean_run_checkout'))
            published = stack.enter_context(patch.object(host, 'publish'))

            def step(c, run, sha, action, *proof):
                if action == 'prepare':
                    host.save(run / 'built.json', row)
                elif action == 'install':
                    self.assertEqual(proof, ('--built-sha256', host.digest(run / 'built.json')))
                    self.assertEqual(host.load(run / 'state.json')['stage'], 'installing')
                    (run / 'smoke').mkdir()
                    host.save(run / 'smoke/installed-smoke.json', {
                        'contract': 'hwp-installed-smoke-v1', 'kit_sha256': row['kit_sha256'],
                        'exe_sha256': row['exe_sha256']})
                else:
                    self.fail(action)

            child = stack.enter_context(patch.object(host, 'candidate', side_effect=step))
            current.side_effect = ValueError('dirty or superseded')
            with self.assertRaisesRegex(ValueError, 'superseded'):
                host.prepare(c, run, sha, build_only=True)
            self.assertFalse(run.exists())
            current.side_effect = None
            host.prepare(c, run, sha, build_only=True)
            pending = (run / 'state.json').read_bytes()
            self.assertEqual(json.loads(pending)['stage'], 'awaiting_install')
            command.side_effect = host.subprocess.CalledProcessError(1, 'probe', stderr='desktop locked')
            with self.assertRaisesRegex(ValueError, 'desktop locked'):
                host.install_held(c, run, sha)
            self.assertEqual((run / 'state.json').read_bytes(), pending)
            self.assertEqual({p.name for p in run.iterdir()}, {'built.json', 'state.json'})
            child.assert_called_once_with(c, run, sha, 'prepare')
            current.side_effect = ValueError('superseded')
            with self.assertRaisesRegex(ValueError, 'superseded'):
                host.install_held(c, run, sha)
            current.side_effect = command.side_effect = None
            host.save(run / 'built.json', {**row, 'candidate': 'build/other/checked-release'})
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                host.install_held(c, run, sha)
            host.save(run / 'built.json', row)
            host.install_held(c, run, sha)
            self.assertEqual(host.load(run / 'state.json')['stage'], 'awaiting_native')
            self.assertEqual([call.args[3] for call in child.call_args_list], ['prepare', 'install'])
            with self.assertRaisesRegex(ValueError, 'No matching held'):
                host.install_held(c, run, sha)
            published.assert_not_called()

    def test_missing_or_forged_smoke_stops_without_retry(self):
        sha = 'b' * 40
        row = {'exe_sha256': 'a' * 64, 'kit_sha256': 'c' * 64}
        for forgery in (None, {**row, 'contract': 'untrusted'}, {**row, 'contract': 'hwp-installed-smoke-v1',
                                                                'exe_sha256': 'e' * 64}):
            with self.subTest(forgery=forgery), tempfile.TemporaryDirectory() as folder:
                run = Path(folder)

                def fake(*args):
                    if forgery is not None:
                        (run / 'smoke').mkdir()
                        host.save(run / 'smoke/installed-smoke.json', forgery)

                with patch.object(host, 'candidate', side_effect=fake) as child, patch.object(host, 'publish') as publish:
                    with self.assertRaises((ValueError, FileNotFoundError)):
                        host.guarded(run, sha, lambda: host.install_built({}, run, sha, row))
                    self.assertEqual(host.load(run / 'state.json')['stage'], 'stopped')
                    with self.assertRaisesRegex(ValueError, 'No matching held'):
                        host.install_held({}, run, sha)
                    child.assert_called_once()
                    publish.assert_not_called()

    def test_tick_never_consumes_held_install_or_loses_qualified_current_sha(self):
        sha = 'a' * 40
        row = {'head_sha': sha, 'created_at': '2026-01-02T00:00:00Z', 'id': 123, 'status': 'completed',
               'conclusion': 'success'}
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            home = Path(folder)
            run = home / sha[:12]
            run.mkdir()
            cursor = home / 'since.json'
            host.save(cursor, '2026-01-01T00:00:00Z')
            host.state(run, sha, 'awaiting_install')
            stack.enter_context(patch.object(host, 'main_sha', return_value=sha))
            stack.enter_context(patch.object(host, 'accepted', return_value=True))
            observed = stack.enter_context(patch.object(host, 'gh', return_value=json.dumps([{'workflow_runs': [row]}])))
            build = stack.enter_context(patch.object(host, 'prepare'))
            install = stack.enter_context(patch.object(host, 'install_held'))
            publish = stack.enter_context(patch.object(host, 'publish'))
            host.tick({}, home)
            self.assertEqual(host.load(cursor), '2026-01-01T00:00:00Z')
            publish.assert_not_called()
            # A separate host may start observing after this SHA was already pushed.
            host.save(cursor, '2026-01-03T00:00:00Z')
            observed.return_value = json.dumps([{'workflow_runs': []}])
            host.state(run, sha, 'qualified')
            with patch.object(host, 'api', return_value={'workflow_runs': [row]}) as exact:
                host.tick({}, home)
            self.assertIn('head_sha=' + sha, exact.call_args.args[1])
            publish.assert_called_once_with({}, run, sha, row['id'])
            self.assertEqual(host.load(cursor), '2026-01-03T00:00:00Z')
            build.assert_not_called()
            install.assert_not_called()

    def test_clean_index_cannot_hide_modified_release_script_bytes(self):
        import hashlib
        sha = 'a' * 40
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder).resolve()
            src = run / 'src'
            scripts = src / 'scripts'
            scripts.mkdir(parents=True)
            path = scripts / 'release_candidate.py'
            path.write_bytes(b'toy')
            blob = hashlib.sha1(b'blob 3\0toy', usedforsecurity=False).hexdigest()
            answers = [str(src), sha, '', '', f'100644 blob {blob}\tscripts/release_candidate.py\0']
            with patch.object(host, 'git', side_effect=answers):
                host.clean_run_checkout({}, run, sha)
            path.write_bytes(b'swapped')
            with patch.object(host, 'git', side_effect=answers), self.assertRaisesRegex(ValueError, 'script bytes'):
                host.clean_run_checkout({}, run, sha)

    def test_install_child_rejects_changed_held_identity_before_smoke(self):
        import release_candidate
        sha = 'a' * 40
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / sha[:12]
            run.mkdir()
            host.save(run / 'built.json', {'commit': sha, 'kit_sha256': 'b' * 64})
            pin = host.digest(run / 'built.json')
            host.save(run / 'built.json', {'commit': sha, 'kit_sha256': 'c' * 64})
            with (patch.object(release_candidate, 'ROOT', run / 'src'),
                  patch.object(release_candidate.public, 'git', return_value=sha.encode()),
                  patch.object(sys, 'argv', ['release_candidate', 'install', sha, '--built-sha256', pin]),
                  patch.object(release_candidate, 'install') as smoke):
                with self.assertRaisesRegex(ValueError, 'identity changed before install'):
                    release_candidate.main()
                smoke.assert_not_called()

    def test_failed_install_is_not_repeated_or_published_even_after_restart(self):
        sha = 'b' * 40
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            home = Path(folder)
            host.save(home / 'since.json', '2026-01-01T00:00:00Z')
            row = {'created_at': '2026-01-02T00:00:00Z', 'id': 5, 'head_sha': sha,
                   'status': 'completed', 'conclusion': 'success'}
            stack.enter_context(patch.object(host, 'main_sha', return_value=sha))
            stack.enter_context(patch.object(host, 'accepted', return_value=True))
            stack.enter_context(patch.object(host, 'gh', return_value=json.dumps([{'workflow_runs': [row]}])))
            published = stack.enter_context(patch.object(host, 'publish'))

            def fail(c, run, commit):
                run.mkdir()
                host.state(run, commit, 'installing')
                raise ValueError('GUI not rendered')

            started = stack.enter_context(patch.object(host, 'prepare', side_effect=fail))
            with self.assertRaisesRegex(ValueError, 'GUI not rendered'):
                host.tick({}, home)
            host.tick({}, home)
            self.assertEqual(started.call_count, 1)
            self.assertEqual(host.load(home / sha[:12] / 'state.json')['failed_stage'], 'installing')
            published.assert_not_called()

    def test_unaccepted_remote_and_obsolete_qualified_builds_cannot_publish(self):
        old, new = 'a' * 40, 'b' * 40
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            home = Path(folder)
            host.save(home / 'since.json', '2026-01-01T00:00:00Z')
            (home / old[:12]).mkdir()
            host.state(home / old[:12], old, 'qualified')
            rows = [{'created_at': f'2026-01-0{i}T00:00:00Z', 'id': i, 'head_sha': sha,
                     'status': 'completed', 'conclusion': 'success'} for i, sha in enumerate([old, new], 2)]
            stack.enter_context(patch.object(host, 'main_sha', return_value=new))
            stack.enter_context(patch.object(host, 'accepted', side_effect=lambda c, sha: sha == old))
            stack.enter_context(patch.object(host, 'gh', return_value=json.dumps([{'workflow_runs': rows}])))
            with patch.object(host, 'publish') as publish:
                host.tick({}, home)
                publish.assert_not_called()
            self.assertFalse((home / new[:12]).exists())

    def test_remote_asset_substitution_and_draft_status_block_release(self):
        sha, tag, digest = 'b' * 40, 'test-tag', 'a' * 64
        hashes = {'kit': {'bytes': 99, 'sha256': digest}}
        remote = {'tag_name': tag, 'target_commitish': sha, 'draft': True, 'prerelease': True,
                  'assets': [{'state': 'uploaded', 'name': 'kit', 'digest': 'sha256:' + '0' * 64, 'size': 99}]}
        with self.assertRaisesRegex(ValueError, 'digests'):
            host.check_remote(remote, sha, tag, hashes, draft=True)
        remote['assets'][0]['digest'] = 'sha256:' + digest
        with self.assertRaisesRegex(ValueError, 'identity'):
            host.check_remote(remote, sha, tag, hashes, draft=False)

    def test_prepared_only_normal_launch_never_opens_setup_on_drift(self):
        import hwp_setup_ui as ui
        backend = Mock()
        with (patch.dict('os.environ', HWP_REVIEW_REQUIRE_PREPARED='1'),
              patch.object(ui.setup, 'statuses_ready', return_value=False),
              patch.object(ui, 'run', side_effect=AssertionError('opened setup')),
              patch.object(ui, '_show_preparation_error', side_effect=AssertionError('opened a dialog'))):
            self.assertFalse(ui.ensure_ready(backend=backend))
            backend.installed_status.side_effect = OSError('prerequisite unavailable')
            self.assertFalse(ui.ensure_ready(backend=backend))

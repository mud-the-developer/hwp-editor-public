"""Run the external agent's real CLI against disposable HWPX copies, without a GUI or provider."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_hwpx_edit_cli import fixture

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / ".agents/skills/hwpx-edit/scripts/hwp_cli.py"


class AgentCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "문서 작업"
        self.root.mkdir()
        self.doc = self.root / "팀 회의.hwpx"
        self.original = fixture(text='검토 예정 & "회의"')
        self.doc.write_bytes(self.original)
        self.sha = hashlib.sha256(self.original).hexdigest()

    def cli(self, *args, stdin=None, code=0):
        proc = subprocess.run([sys.executable, "-I", "-B", str(CLI), "--editor-root", REPO, "--workspace", self.root, *args],
                              cwd=self.root.parent, input=stdin or b"", capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        out, silent = (proc.stdout, proc.stderr) if code == 0 else (proc.stderr, proc.stdout)
        self.assertEqual(silent, b"")
        result = json.loads(out.decode("utf-8"))
        self.assertIs(result["ok"], code == 0)
        if code != 0:
            self.assertIsInstance(result["error"], str)
            if code == 3:
                self.assertEqual(set(result), {"ok", "written", "error"})
                self.assertIs(result["written"], False)
            else:
                self.assertEqual(set(result), {"ok", "error"})
        return result

    def test_detached_skill_uses_the_selected_checkout_not_the_document_directory(self):
        installed = self.root.parent / "installed" / "hwpx-edit"
        shutil.copytree(CLI.parent.parent, installed)
        (self.root / "hwp_workspace.py").write_text("raise RuntimeError('wrong runtime')", encoding="utf-8")
        command = [sys.executable, "-I", "-B", str(installed / "scripts" / CLI.name)]
        good = subprocess.run([*command, "--editor-root", REPO, "--workspace", ".", "inspect", self.doc.name],
                              cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout)["source_sha256"], self.sha)
        bad = subprocess.run([*command, "--editor-root", self.root, "--workspace", ".", "inspect", self.doc.name],
                             cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(bad.returncode, 2)
        self.assertFalse(json.loads(bad.stderr)["ok"])
        self.assertFalse((self.root / ".hwpreview").exists())

    def test_workspace_is_required_even_from_the_document_directory_or_without_editor_root(self):
        command = [sys.executable, "-I", "-B", str(CLI)]
        change = ["edit", self.doc.name, "--find=검토 예정", "--replace=완료", "--output", "copy.hwpx",
                  "--expect-sha256", self.sha, "--expect-result-sha256", self.sha]
        for editor_root in ([], ["--editor-root", REPO]):
            with self.subTest(editor_root=editor_root):
                proc = subprocess.run([*command, *editor_root, *change], cwd=self.root,
                                      capture_output=True, timeout=10)
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                result = json.loads(proc.stderr.decode("utf-8"))
                self.assertEqual(set(result), {"ok", "error"})
                self.assertIs(result["ok"], False)
                self.assertIn("--workspace", result["error"])
        self.assertEqual(self.doc.read_bytes(), self.original)
        self.assertEqual(list(self.root.iterdir()), [self.doc])

    def test_agent_reads_previews_and_publishes_exact_candidate_to_fresh_copy(self):
        read = self.cli("inspect", self.doc.name)
        self.assertEqual([r["text"] for r in read["runs"]], ['검토 예정 & "회의"'])
        self.assertEqual(read["source_sha256"], self.sha)
        change = json.dumps({"find": "검토 예정", "replace": "검토 완료 <A>"}, ensure_ascii=False).encode()
        operation = (self.doc.name, "--stdin", "--expect-sha256", read["source_sha256"])
        plan = self.cli("preview", *operation, stdin=change)
        self.assertEqual((plan["written"], plan["before"], plan["after"]),
                         (False, '검토 예정 & "회의"', '검토 완료 <A> & "회의"'))
        self.assertEqual(list(self.root.iterdir()), [self.doc])
        dest = self.root / "검토본.hwpx"
        self.cli("edit", *operation, "--output", dest.name, "--expect-result-sha256", self.sha, stdin=change, code=3)
        self.assertFalse(dest.exists())
        self.assertFalse((self.root / ".hwpreview").exists())
        result = self.cli("edit", *operation, "--output", dest.name, "--expect-result-sha256", plan["sha256"], stdin=change)
        self.assertTrue(result["written"])
        self.assertEqual(result["source_sha256"], self.sha)
        self.assertEqual(result["sha256"], plan["sha256"])
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), plan["sha256"])
        self.assertEqual(self.cli("inspect", dest.name)["runs"][0]["text"], plan["after"])
        self.assertEqual(self.doc.read_bytes(), self.original)
        self.assertEqual((self.root / ".hwpreview/originals" / (self.sha + ".hwpx")).read_bytes(), self.original)
        self.cli("edit", *operation, "--output", dest.name, "--expect-result-sha256", plan["sha256"], stdin=change, code=3)
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), plan["sha256"])

    def test_skill_and_manual_studio_publish_identical_reviewed_bytes(self):
        from hwp_gui import Studio

        args = (self.doc.name, "--find=검토 예정", "--replace=검토 완료")
        plan = self.cli("preview", *args)
        copy = self.root / "스킬 사본.hwpx"
        self.cli("edit", *args, "--output", copy.name, "--expect-sha256", plan["source_sha256"],
                 "--expect-result-sha256", plan["sha256"])
        studio = Studio(self.root)
        selected = studio.dispatch("document.open", {"path": self.doc.name}, studio.revision)
        change = {"find": "검토 예정", "replace": "검토 완료"}
        manual = studio.dispatch("document.preview", change, selected["revision"])
        self.assertEqual(manual["path"], self.doc.name)
        for key in ("source_sha256", "sha256", "before", "after"):
            self.assertEqual(manual[key], plan[key])
        studio.dispatch("document.edit", {**change, "candidate_sha256": manual["sha256"]}, selected["revision"])
        self.assertEqual(self.doc.read_bytes(), copy.read_bytes())

    def test_immutable_input_and_fresh_output_required_even_for_unsigned_hwpx(self):
        change = (self.doc.name, "--find=검토 예정", "--replace=완료")
        candidate = self.cli("preview", *change)["sha256"]
        binding = ("--expect-sha256", self.sha, "--expect-result-sha256", candidate)
        self.cli("edit", *change, *binding, code=2)
        self.cli("edit", *change, *binding, "--in-place", code=2)
        self.cli("edit", *change, *binding, "--output", self.doc.name, code=3)
        self.cli("edit", *change, *binding, "--output", "사본.hwp", code=3)
        dest = ("--output", "사본.hwpx")
        self.cli("edit", *change, *dest, "--expect-sha256", self.sha, code=2)
        self.cli("edit", *change, *dest, "--expect-result-sha256", candidate, code=2)
        self.assertEqual(self.doc.read_bytes(), self.original)
        changed = fixture(text="검토 예정, 외부 변경")
        self.doc.write_bytes(changed)
        self.cli("edit", *change, *binding, *dest, code=3)
        self.assertEqual(self.doc.read_bytes(), changed)
        self.assertEqual(list(self.root.iterdir()), [self.doc])

    def test_edit_refuses_a_busy_source_without_publishing_or_seeding_history(self):
        from hwp_workspace import _edit_reservation

        change = (self.doc.name, "--find=검토 예정", "--replace=완료")
        candidate = self.cli("preview", *change)["sha256"]
        with _edit_reservation(self.doc):
            self.cli("edit", *change, "--output", "사본.hwpx", "--expect-sha256", self.sha, "--expect-result-sha256", candidate, code=3)
        self.assertEqual(self.doc.read_bytes(), self.original)
        self.assertFalse((self.root / ".hwpreview/history").exists())
        self.assertFalse((self.root / ".hwpreview/originals").exists())

    def test_edit_error_after_publication_does_not_claim_a_refusal(self):
        from contextlib import redirect_stderr, redirect_stdout
        import io
        import runpy
        from unittest.mock import patch

        import hwp_workspace

        change = (self.doc.name, "--find=검토 예정", "--replace=완료")
        candidate = self.cli("preview", *change)["sha256"]
        publish = hwp_workspace.edit_live_phrase

        def fail_after_publish(*args, **kwargs):
            publish(*args, **kwargs)
            raise OSError("post-publication failure")

        main = runpy.run_path(str(CLI))["main"]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (patch.object(hwp_workspace, "edit_live_phrase", fail_after_publish),
              patch.object(sys, "path", sys.path.copy()), redirect_stdout(stdout), redirect_stderr(stderr)):
            code = main(["--editor-root", str(REPO), "--workspace", str(self.root), "edit", *change,
                         "--output", "사본.hwpx", "--expect-sha256", self.sha, "--expect-result-sha256", candidate])
        self.assertEqual((code, stdout.getvalue()), (1, ""))
        self.assertEqual(json.loads(stderr.getvalue()), {"ok": False, "error": "post-publication failure"})
        self.assertEqual(hashlib.sha256((self.root / "사본.hwpx").read_bytes()).hexdigest(), candidate)
        self.assertEqual(self.doc.read_bytes(), self.original)

    def test_pagination_is_bound_to_a_revision_and_complex_text_is_not_reported_as_plain(self):
        self.doc.write_bytes(fixture(body='<hp:t>첫 구간</hp:t><hp:t>둘째</hp:t>'.encode()))
        first = self.cli("inspect", self.doc.name, "--limit", "1")
        self.assertEqual([r["text"] for r in first["runs"]], ["첫 구간"])
        next_args = ("inspect", self.doc.name, "--offset", str(first["next_offset"]), "--expect-sha256", first["source_sha256"])
        second = self.cli(*next_args)
        self.assertEqual([r["text"] for r in second["runs"]], ["둘째"])
        self.assertIsNone(second["next_offset"])
        self.doc.write_bytes(fixture(body='<hp:t>서식<hp:tab/>구간</hp:t>'.encode()))
        self.cli(*next_args, code=1)
        self.assertEqual(self.cli("inspect", self.doc.name)["runs"], [])
        self.assertFalse((self.root / ".hwpreview").exists())

    def test_failed_preview_and_invalid_requests_never_create_outputs_or_history(self):
        repeated = fixture(text="반복 반복")
        self.doc.write_bytes(repeated)
        self.cli("preview", self.doc.name, "--find=반복", "--replace=한번", code=1)
        self.cli("edit", self.doc.name, "--find=반복", "--replace=한번", "--output", "사본.hwpx",
                 "--expect-sha256", hashlib.sha256(repeated).hexdigest(), "--expect-result-sha256", self.sha, code=3)
        for raw in (b'{"find":"x","find":"y","replace":"z"}', b'{"find":false,"replace":"z"}', b'\xff'):
            with self.subTest(raw=raw):
                self.cli("edit", self.doc.name, "--stdin", "--output", "사본.hwpx", "--expect-sha256", self.sha,
                         "--expect-result-sha256", self.sha, stdin=raw, code=2)
        self.doc.write_bytes(fixture(extra=("META-INF/data.rdf", b'<s:Signature xmlns:s="http://www.w3.org/2000/09/xmldsig#"/>')))
        self.cli("inspect", self.doc.name, code=1)
        self.assertEqual(list(self.root.iterdir()), [self.doc])

    def test_inspect_refuses_the_same_valid_bytes_outside_the_workspace_and_under_a_protected_name(self):
        self.assertEqual(self.cli("inspect", self.doc.name)["source_sha256"], self.sha)
        (self.root.parent / "outside.hwpx").write_bytes(self.original)
        self.cli("inspect", str(self.root.parent / "outside.hwpx"), code=1)
        self.doc.rename(self.root / "baseline.hwpx")
        self.cli("inspect", "baseline.hwpx", code=1)
        self.assertEqual([p.name for p in self.root.iterdir()], ["baseline.hwpx"])


if __name__ == "__main__":
    unittest.main()

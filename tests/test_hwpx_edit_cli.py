"""Real document command on unsigned, generated Korean HWPX; no UI or provider."""
from __future__ import annotations

import base64
import hashlib
from html import escape
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import hwp_blank_document as blank
import hwp_workspace as workspace

ENTRY = SCRIPTS / "hwp_desktop.py"
SECTION = "Contents/section0.xml"
TEXT = "이번 결재 보고서의 결론 & 근거입니다."
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


def fixture(text=TEXT, *, body=None, extra=None):
    """Use the real blank serializer, with one declared binary and styled body."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blank.blank_document())) as src, zipfile.ZipFile(buffer, "w") as dest:
        dest.comment = b"synthetic package comment"
        for info in src.infolist():
            data = src.read(info)
            if info.filename == SECTION:
                chunks = data.split(b"<hp:t />")
                if len(chunks) != 4:
                    raise AssertionError("Unexpected generated blank structure")
                run = body if body is not None else b"<hp:t>" + escape(text, quote=False).encode() + b"</hp:t>"
                data = chunks[0] + b"<hp:t />" + chunks[1] + run + chunks[2] + b"<hp:t />" + chunks[3]
            if info.filename == "Contents/content.hpf":
                data = data.replace(b"</opf:manifest>", b'<opf:item id="pixel" href="BinData/pixel.png" media-type="image/png"/></opf:manifest>')
            dest.writestr(info, data)
        dest.writestr("BinData/pixel.png", PIXEL, compress_type=zipfile.ZIP_DEFLATED)
        if extra:
            dest.writestr(*extra)
    return buffer.getvalue()


class HwpxEditCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.doc = self.root / "작업 문서.hwpx"
        self.original = fixture()
        self.doc.write_bytes(self.original)

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, str(ENTRY), *map(str, args)], cwd=self.root,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=25, check=False)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr.decode("utf-8", errors="replace"))
        self.assertFalse(proc.stderr if ok else proc.stdout)
        receipt = json.loads(proc.stdout if ok else proc.stderr)
        self.assertIs(receipt["ok"], ok)
        return receipt

    def test_real_in_place_spelling_xml_escaping_backup_and_locked_package(self):
        receipt = self.cli("--hwpx-edit", self.doc.name, "--find", "결재 보고서", "--replace", "결제 <초안> & 보고서")
        saved = self.doc.read_bytes()
        old_sha = hashlib.sha256(self.original).hexdigest()
        self.assertEqual(receipt, {"ok": True, "path": str(self.doc), "source_sha256": old_sha,
                                   "sha256": hashlib.sha256(saved).hexdigest()})
        self.assertEqual((self.root / ".hwpreview" / "originals" / (old_sha + ".hwpx")).read_bytes(), self.original)
        with zipfile.ZipFile(io.BytesIO(self.original)) as before, zipfile.ZipFile(io.BytesIO(saved)) as after:
            self.assertEqual(after.comment, before.comment)
            self.assertEqual(after.namelist(), before.namelist())
            for src, dst in zip(before.infolist(), after.infolist()):
                keys = ("date_time", "compress_type", "external_attr", "comment", "extra")
                self.assertEqual([getattr(src, k) for k in keys], [getattr(dst, k) for k in keys])
                expected = before.read(src)
                if src.filename == SECTION:
                    expected = expected.replace("결재 보고서".encode(), "결제 &lt;초안&gt; &amp; 보고서".encode())
                self.assertEqual(after.read(dst), expected, src.filename)
        self.assertFalse(list(self.root.glob(".hwpx-*")))

    def test_real_blank_fill_and_fresh_output_never_clobber(self):
        raw = blank.blank_document()
        self.doc.write_bytes(raw)
        new = self.root / "첫 문장.hwpx"
        args = ("--hwpx-edit", self.doc.name, "--find=", "--replace", "첫 문장", "--output", new.name)
        self.cli(*args)
        saved = new.read_bytes()
        with zipfile.ZipFile(io.BytesIO(saved)) as package:
            anchors = workspace.review.text_nodes(SECTION, package.read(SECTION))
            self.assertEqual([a["old_text"] for a in anchors], ["", "첫 문장", ""])
        self.cli(*args, ok=False)
        self.assertEqual(self.doc.read_bytes(), raw)
        self.assertEqual(new.read_bytes(), saved)

    def test_real_ambiguous_and_protected_commands_fail_closed(self):
        self.cli("--hwpx-edit", self.doc.name, "--find", "결", "--replace", "글", ok=False)
        protected = self.root / "example" / self.doc.name
        protected.parent.mkdir()
        protected.write_bytes(self.original)
        self.cli("--hwpx-edit", protected, "--find", "결재", "--replace", "결제", ok=False)
        self.assertEqual(protected.read_bytes(), self.original)
        self.assertEqual(self.doc.read_bytes(), self.original)
        self.assertFalse((self.root / ".hwpreview").exists())

    def test_unsupported_inputs_never_publish(self):
        hp = lambda value: ("<hp:t>" + value + "</hp:t>").encode()
        out = self.root / "new.hwpx"
        for raw, find in [(fixture(text="aaaa"), "aaa"), (self.original, "없는 글"),
                          (fixture(body=hp("나") + hp("눔")), "나눔"),
                          (fixture(body=hp("단<hp:tab/>어")), "단어"),
                          (fixture(extra=("META-INF/signatures.xml", "<signature/>")), "결재"),
                          (fixture(extra=("META-INF/encryption.xml", "<encrypted/>")), "결재"),
                          (fixture(extra=("../unsafe.xml", "<x/>")), "결재")]:
            with self.subTest(find=find):
                self.doc.write_bytes(raw)
                with self.assertRaises(ValueError):
                    workspace.edit_live_phrase(self.root, self.doc, find, "다른 글", output=out)
                self.assertEqual(self.doc.read_bytes(), raw)
                self.assertFalse(out.exists())
        self.doc.write_bytes(fixture(body=hp("문장<hp:tab/>복합")))
        self.cli("--hwpx-edit", self.doc, "--find", "문장", "--replace", "수정", "--output", out, ok=False)
        self.assertFalse(out.exists())
        self.assertFalse((self.root / ".hwpreview").exists())

    def test_drift_between_capture_and_publication_preserves_concurrent_edit(self):
        changed = fixture(text="다른 편집자가 저장한 문장")
        gate = workspace.review.structural_gate

        def external_save(*args):
            gate(*args)
            self.doc.write_bytes(changed)

        with patch.object(workspace.review, "structural_gate", side_effect=external_save):
            with self.assertRaisesRegex(ValueError, "원본이 바뀌어"):
                workspace.edit_live_phrase(self.root, self.doc, "결재", "결제")
        self.assertEqual(self.doc.read_bytes(), changed)
        self.assertFalse(list(self.root.glob(".hwpx-*")))

    def test_late_output_collision_keeps_competitors_bytes(self):
        out = self.root / "새 파일.hwpx"
        publish = workspace._publish_fresh

        def concurrent_create(temp, dest):
            if dest == out:
                dest.write_bytes(b"other writer")
            return publish(temp, dest)

        with patch.object(workspace, "_publish_fresh", side_effect=concurrent_create):
            with self.assertRaises(workspace.EditRefused):
                workspace.edit_live_phrase(self.root, self.doc, "결재", "결제", output=out)
        self.assertEqual(out.read_bytes(), b"other writer")
        self.assertEqual(self.doc.read_bytes(), self.original)

    def test_lost_result_after_copy_publication_is_not_a_refusal(self):
        out = self.root / "새 파일.hwpx"
        publish = workspace._publish_fresh

        def lost_receipt(temp, dest):
            publish(temp, dest)
            if dest == out:
                raise OSError("lost result")

        with patch.object(workspace, "_publish_fresh", side_effect=lost_receipt):
            with self.assertRaisesRegex(OSError, "lost result"):
                workspace.edit_live_phrase(self.root, self.doc, "결재", "결제", output=out)
        self.assertEqual(workspace.inspect_live_text(self.root, out)["runs"][0]["text"], TEXT.replace("결재", "결제"))

    def test_protected_name_outside_workspace_and_hardlink(self):
        target = self.root / "alias.hwpx"
        with self.assertRaises(ValueError):
            workspace.edit_live_phrase(self.root, self.doc, "결재", "결제", output=self.root / "baseline.hwpx")
        with self.assertRaises(ValueError):
            workspace.edit_live_phrase(self.root, self.doc, "결재", "결제", output=self.root.parent / "foreign.hwpx")
        os.link(self.doc, target)
        self.cli("--hwpx-edit", target.name, "--find", "결재", "--replace", "결제", ok=False)
        self.assertEqual(target.read_bytes(), self.original)
        self.assertEqual(self.doc.read_bytes(), self.original)

    @unittest.skipUnless(os.name == "nt", "Windows sharing violations")
    def test_another_writer_blocks_publication_without_truncating(self):
        with self.doc.open("r+b"):
            self.cli("--hwpx-edit", self.doc.name, "--find", "결재", "--replace", "결제", ok=False)
        self.assertEqual(self.doc.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob(".hwpx-*")))

    @unittest.skipUnless(os.name == "nt", "Windows redirected standard handles")
    def test_real_inherited_error_handle_with_no_python_streams(self):
        # Reproduce the --windowed interpreter state without needing a new EXE.
        script = "import runpy,sys; sys.argv=sys.argv[1:]; sys.stdout=sys.stderr=None; runpy.run_path(sys.argv[0], run_name='__main__')"
        proc = subprocess.run([sys.executable, "-c", script, str(ENTRY), "--hwpx-edit", self.doc.name], cwd=self.root,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=25, check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(json.loads(proc.stderr)["ok"])


if __name__ == "__main__":
    unittest.main()

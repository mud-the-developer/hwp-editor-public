"""Real HWP5 to HWPX export using the pinned local serializer, without Hancom."""

from functools import cache
import hashlib
import io
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

import olefile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hwp_binary_copy as binary

TEXT = ("업무 보고 양식", "운영 결과를 입력하세요", "보고 종료")
_CREATE = r"""
import { readFileSync } from 'node:fs';
import { HwpDocument, initSync } from './native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp.js';
initSync({ module: readFileSync('./native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp_bg.wasm') });
const doc = HwpDocument.createEmpty();
try {
  doc.createBlankDocument();
  const lines = JSON.parse(process.argv[1]);
  for (let i = 0; i < lines.length; i++) {
    if (i) doc.splitParagraph(0, i - 1, lines[i - 1].length);
    doc.insertText(0, i, 0, lines[i]);
  }
  const result = doc.exportHwpWithReport();
  try {
    if (JSON.parse(result.contentLoss()).count !== 0) throw new Error('Lossy test input');
    process.stdout.write(result.takeBytes());
  } finally { result.free(); }
} finally {
  doc.free();
}
"""


@cache
def sample_hwp():
    import json

    try:
        node = binary._node_executable()
    except ValueError:
        raise unittest.SkipTest("Node.js is required for the real HWP5 serializer") from None
    env = {"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")} if os.name == "nt" else {}
    return subprocess.run([str(node), "--input-type=module", "--eval", _CREATE, json.dumps(TEXT)],
                          cwd=ROOT, env=env, capture_output=True, timeout=15, check=True).stdout


def with_flags(raw, mask, offset=36):
    stream = io.BytesIO(raw)
    with olefile.OleFileIO(stream, write_mode=True) as document:
        header = bytearray(document.openstream("FileHeader").read())
        (flags,) = struct.unpack_from("<I", header, offset)
        struct.pack_into("<I", header, offset, flags | mask)
        document.write_stream("FileHeader", bytes(header))
    return stream.getvalue()


def rename_fixture_stream(raw, old, new):
    """Rename one directory entry in a single-child test storage, preserving its bytes."""
    def entry_name(name):
        data = (name + "\0").encode("utf-16le")
        return data.ljust(64, b"\0") + struct.pack("<H", len(data)) + b"\x02"

    before, after = entry_name(old), entry_name(new)
    if raw.count(before) != 1:
        raise AssertionError("Expected one serializer directory entry")
    return raw.replace(before, after, 1)


class HwpBinaryCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = sample_hwp()

    def test_signed_source_is_unchanged_and_export_is_deterministic_and_readable(self):
        signed = with_flags(self.raw, (1 << 7) | (1 << 9))
        original = hashlib.sha256(signed).hexdigest()
        with patch.dict(os.environ, {"NODE_OPTIONS": "--not-a-real-node-option"}):
            first, marked = binary.convert_hwp5(signed)
            second, marked_again = binary.convert_hwp5(signed)
        self.assertTrue(marked and marked_again)
        self.assertEqual(hashlib.sha256(first).digest(), hashlib.sha256(second).digest())
        self.assertEqual(hashlib.sha256(signed).hexdigest(), original)
        self.assertNotEqual(first, signed)
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertEqual(archive.read("mimetype"), b"application/hwp+zip")
            section = ET.fromstring(archive.read("Contents/section0.xml"))
            text = [node.text for node in section.iter("{http://www.hancom.co.kr/hwpml/2011/paragraph}t")]
            for line in TEXT:
                self.assertIn(line, "".join(t or "" for t in text))

    def test_unsigned_and_signature_stream_only_are_distinguished(self):
        self.assertFalse(binary.convert_hwp5(self.raw)[1])
        marked = rename_fixture_stream(self.raw, "_LinkDoc", "DigitalSignature")
        self.assertTrue(binary.convert_hwp5(marked)[1])

    def test_hancom_default_script_containers_and_custom_code(self):
        from shutil import which
        from tempfile import TemporaryDirectory
        import zlib

        gsf = which("gsf")
        if not gsf:
            self.skipTest("libgsf is optional for constructing this synthetic OLE fixture")
        bindings = "var Documents = XHwpDocuments;\r\nvar Document = Documents.Active_XHwpDocument;\r\n"
        empty_handler = "function OnDocument_New()\r\n{\r\n\t//todo : \r\n}\r\n\r\n"
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            streams = base / "streams"
            streams.mkdir()
            with olefile.OleFileIO(io.BytesIO(self.raw)) as source:
                for parts in source.listdir():
                    # A filesystem name must be portable; rhwp admits both summary-stream spellings.
                    dest = streams.joinpath(*[part.lstrip("\x05") for part in parts])
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    dest.write_bytes(source.openstream(parts).read())
            for i, handler in enumerate(("", empty_handler, "var custom = 1;")):
                fields = (bindings, handler, "", "")
                packet = b"".join(struct.pack("<I", len(s)) + s.encode("utf-16-le") for s in fields) + b"\xff" * 4
                compressor = zlib.compressobj(wbits=-15)
                (streams / "Scripts/DefaultJScript").write_bytes(compressor.compress(packet) + compressor.flush())
                file = base / f"form-{i}.hwp"
                subprocess.run([gsf, "createole", str(file), *sorted(p.name for p in streams.iterdir())],
                               cwd=streams, capture_output=True, check=True, timeout=10)
                if handler == "var custom = 1;":
                    with self.assertRaisesRegex(ValueError, "보호"):
                        binary.convert_hwp5(file.read_bytes(), workspace=base)
                else:
                    output, signed = binary.convert_hwp5(file.read_bytes(), workspace=base)
                    self.assertFalse(signed)
                    with zipfile.ZipFile(io.BytesIO(output)) as package:
                        self.assertIn(TEXT[1].encode(), package.read("Contents/section0.xml"))

    def test_document_workspace_cannot_supply_the_converter_executable(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            tools = workspace / "bin"
            tools.mkdir()
            # An executable-looking workspace file must never be launched, even
            # when the caller supplied its absolute directory first in PATH.
            candidate = tools / ("node.exe" if os.name == "nt" else "node")
            candidate.touch(mode=0o700)
            with patch.dict(os.environ, {"PATH": str(tools)}), self.assertRaisesRegex(ValueError, "Node.js"):
                binary.convert_hwp5(self.raw, workspace=workspace)

    def test_node_path_on_case_or_unicode_insensitive_volume(self):
        from tempfile import TemporaryDirectory
        import unicodedata

        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            workspace = base / "한글Workspace"
            workspace.mkdir()
            alias = base / unicodedata.normalize("NFD", "한글workspace")
            if not alias.is_dir():
                self.skipTest("Volume distinguishes both workspace spellings")
            tools = workspace / "bin"
            tools.mkdir()
            name = "node.exe" if os.name == "nt" else "node"
            (tools / name).touch(mode=0o700)
            trusted = binary._node_executable()
            with patch.dict(os.environ, {"PATH": os.pathsep.join((str(alias / "bin"), str(trusted.parent)))}):
                self.assertTrue(binary._node_executable(workspace).samefile(trusted))

    def test_protection_flags_and_unknown_stream_refuse_before_worker(self):
        with patch.object(binary, "_export_hwpx") as worker:
            # No protection marker may reach the external converter.
            for flag in (1, 2, 4, 8, 10, 31):
                with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "보호"):
                    binary.convert_hwp5(with_flags(self.raw, (1 << 7) | (1 << flag)))
            for offset in (40, 44):  # FileHeader license restrictions and EncryptVersion, respectively.
                with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "보호"):
                    binary.convert_hwp5(with_flags(with_flags(self.raw, 1 << 7), 0x80, offset))
            protected = rename_fixture_stream(with_flags(self.raw, 1 << 7), "_LinkDoc", "CertDrmHeader")
            with self.assertRaisesRegex(ValueError, "보호"):
                binary.convert_hwp5(protected)
            worker.assert_not_called()

    def test_ole_magic_is_not_enough_and_missing_body_refuses_before_worker(self):
        with patch.object(binary, "_export_hwpx") as worker:
            for broken in (olefile.MAGIC + bytes(504), rename_fixture_stream(self.raw, "Section0", "Section1")):
                with self.subTest(broken_size=len(broken)), self.assertRaisesRegex(ValueError, "구조"):
                    binary.convert_hwp5(broken)
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()

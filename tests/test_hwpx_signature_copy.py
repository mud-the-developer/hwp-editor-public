"""Detached signatures on real HWPX packages; all ZIP fixtures stay in memory."""

import base64
from io import BytesIO
from pathlib import Path
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hwp_blank_document import blank_document
from hwp_hwpx_copy import unsigned_hwpx
import hwp_review as review
import hwp_template_draft as draft
from hwp_workspace import validate_hwpx_bytes


SECTION = "Contents/section0.xml"
HEADER = "Contents/header.xml"
HPF = "Contents/content.hpf"
MANIFEST = "META-INF/manifest.xml"
CONTAINER = "META-INF/container.xml"
SIGNATURE = "META-INF/signatures.xml"
IMAGE = "BinData/signature.png"
BODY = "변경하지 않을 실제 본문"
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")
DS = b"http://www.w3.org/2000/09/xmldsig#"
OCF = b"urn:oasis:names:tc:opendocument:xmlns:container"
ODF = b"urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
ODF_SIGNATURE = b"urn:oasis:names:tc:opendocument:xmlns:digitalsignature:1.0"
ENC = b"http://www.w3.org/2001/04/xmlenc#"
# This fixture has the syntax of a detached signature but is not authentic.
SIG = (b'<ds:Signature xmlns:ds="' + DS + b'"><ds:SignedInfo>'
       b'<ds:Reference URI="Contents/section0.xml"><ds:DigestMethod Algorithm="' + ENC
       + b'sha256"/></ds:Reference>'
       b'<ds:Reference URI="https://example.invalid/not-fetched"/>'
       b'</ds:SignedInfo><ds:SignatureValue>AAAA</ds:SignatureValue>'
       b'<ds:KeyInfo><ds:X509Data><ds:X509Certificate>AAAA</ds:X509Certificate></ds:X509Data></ds:KeyInfo>'
       b'</ds:Signature>')


def fixture(*, changes=None, extras=()):
    changes = changes or {}
    output = BytesIO()
    with zipfile.ZipFile(BytesIO(blank_document())) as source, zipfile.ZipFile(output, "w") as target:
        target.comment = b"original package comment"
        for member in source.infolist():
            data = source.read(member)
            if member.filename == SECTION:
                data = data.replace(b"<hp:t />", f"<hp:t>{BODY}</hp:t>".encode(), 1)
            elif member.filename == HPF:
                data = data.replace(b"</opf:manifest>",
                                    b'<opf:item id="stamp" href="BinData/signature.png" media-type="image/png"/>'
                                    b"</opf:manifest>")
            if member.filename in changes:
                data = changes[member.filename](data)
            target.writestr(member, data)
        for name, content in extras:
            target.writestr(name, content)
        stamp = zipfile.ZipInfo(IMAGE, (2023, 2, 12, 10, 52, 6))
        stamp.compress_type = zipfile.ZIP_STORED
        stamp.comment = b"visible stamp"
        stamp.extra = b"\xfe\xca\x03\x00xyz"
        stamp.internal_attr = 1
        stamp.external_attr = 0o100640 << 16
        stamp.create_system = 3
        target.writestr(stamp, PIXEL)
    return output.getvalue()


class HwpxSignatureCopyTests(unittest.TestCase):
    def test_unsigned_returns_original_object_and_visible_stamp_is_admitted(self):
        original = fixture()
        candidate, removed = unsigned_hwpx(original)
        self.assertIs(candidate, original)
        self.assertIs(removed, False)
        parts = draft.parts_from(candidate)
        self.assertEqual(review.body_sections(parts), [SECTION])
        self.assertEqual(parts[IMAGE], PIXEL)

    def test_known_detached_roots_remove_only_signature_zip_entries(self):
        cases = (
            (SIGNATURE, b'<signatures xmlns="' + OCF + b'">' + SIG + b"</signatures>"),
            ("META-INF/signature.xml", SIG),
            ("META-INF/signature.xml", b'<document-signatures xmlns="' + ODF_SIGNATURE + b'">'
             + SIG + b"</document-signatures>"),
        )
        attrs = ("date_time", "compress_type", "extra", "external_attr", "internal_attr", "create_system", "comment")
        for part, signature in cases:
            with self.subTest(part=part, signature_root=signature.split(b">", 1)[0]):
                original = fixture(extras=((part, signature),))
                with self.assertRaises(ValueError):
                    validate_hwpx_bytes(original)
                candidate, removed = unsigned_hwpx(original)
                self.assertIs(removed, True)
                self.assertEqual(unsigned_hwpx(original), (candidate, True))
                self.assertIs(unsigned_hwpx(candidate)[0], candidate)
                validate_hwpx_bytes(candidate)
                with zipfile.ZipFile(BytesIO(original)) as before, zipfile.ZipFile(BytesIO(candidate)) as after:
                    self.assertEqual(before.read(part), signature)
                    self.assertEqual(before.comment, after.comment)
                    self.assertEqual(after.namelist(), [name for name in before.namelist() if name != part])
                    self.assertIn(BODY.encode(), after.read(SECTION))
                    for entry in after.infolist():
                        expected = before.getinfo(entry.filename)
                        self.assertEqual(after.read(entry), before.read(expected), entry.filename)
                        self.assertEqual([getattr(entry, attr) for attr in attrs],
                                         [getattr(expected, attr) for attr in attrs], entry.filename)

    def test_only_exact_manifest_and_container_signature_references_are_removed(self):
        retained = b'<m:file-entry m:full-path="Contents/header.xml" m:media-type="application/xml"/>'
        self_closing = b'<m:file-entry m:full-path="META-INF/signature.xml" m:media-type="" />'
        expanded = b'<m:file-entry m:full-path="META-INF/signatures.xml" m:media-type="application/xmldsig+xml">\n</m:file-entry>'
        manifest = (b'<?xml version="1.0"?><m:manifest xmlns:m="' + ODF + b'">\n<!-- keep this -->\n'
                    + retained + b"\n" + self_closing + expanded + b"</m:manifest>")
        root_entry = b'<ocf:rootfile full-path="META-INF/signatures.xml" media-type="application/xml"/>'
        original = fixture(changes={
            MANIFEST: lambda _: manifest,
            CONTAINER: lambda data: data.replace(b"</ocf:rootfiles>", root_entry + b"</ocf:rootfiles>"),
        }, extras=((SIGNATURE, SIG), ("META-INF/signature.xml", SIG)))
        candidate, removed = unsigned_hwpx(original)
        self.assertIs(removed, True)
        with zipfile.ZipFile(BytesIO(original)) as before, zipfile.ZipFile(BytesIO(candidate)) as after:
            self.assertEqual(after.read(MANIFEST), manifest.replace(self_closing, b"").replace(expanded, b""))
            self.assertEqual(after.read(CONTAINER), before.read(CONTAINER).replace(root_entry, b""))
            for part in (HPF, "META-INF/container.rdf", SECTION, IMAGE):
                self.assertEqual(after.read(part), before.read(part))
            self.assertNotIn(SIGNATURE, after.namelist())
            self.assertNotIn("META-INF/signature.xml", after.namelist())

    def test_refuses_non_signature_payload_in_reserved_members(self):
        for payload in (b"<signature/>", b"<document>Do not lose this document</document>",
                        b'<signatures xmlns="' + OCF + b'">' + SIG + b"<note>Keep this</note></signatures>",
                        SIG.replace(b"</ds:Signature>", b"<ds:Object>document payload</ds:Object></ds:Signature>")):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "서명"):
                unsigned_hwpx(fixture(extras=((SIGNATURE, payload),)))

    def test_refuses_inline_rdf_hpf_and_opc_signatures_and_unresolved_references(self):
        hpf_ref = b'<opf:item id="signature" href="../META-INF/signatures.xml" media-type="application/xml"/>'
        rels = (b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Type="http://schemas.openxmlformats.org/package/2006/relationships/digital-signature/origin"'
                b' Target="origin.sigs" Id="r1"/></Relationships>')
        for raw in (
            fixture(changes={SECTION: lambda data: data.replace(b"</hs:sec>", SIG + b"</hs:sec>")}),
            fixture(extras=(("Metadata/detached.rdf", SIG),)),
            fixture(changes={HPF: lambda data: data.replace(b"</opf:metadata>", SIG + b"</opf:metadata>")}),
            fixture(changes={HPF: lambda data: data.replace(b"</opf:manifest>", hpf_ref + b"</opf:manifest>")},
                    extras=((SIGNATURE, SIG),)),
            fixture(extras=(("_rels/.rels", rels),)),
            fixture(changes={MANIFEST: lambda _: b'<m:manifest xmlns:m="' + ODF
                    + b'"><m:file-entry m:full-path="META-INF/signatures.xml"/></m:manifest>'}),
        ):
            with self.subTest(raw_length=len(raw)), self.assertRaisesRegex(ValueError, "서명"):
                unsigned_hwpx(raw)
        with self.assertRaises(ValueError):
            unsigned_hwpx(fixture(extras=(("_xmlsignatures/sig1.xml", SIG),)))

    def test_protection_in_signed_fixture_is_never_removed(self):
        mixed_sig = SIG.replace(b"</ds:Signature>", b'<e:EncryptedData xmlns:e="' + ENC + b'"/></ds:Signature>')
        protected_ref = (b'<m:manifest xmlns:m="' + ODF + b'">'
                         b'<m:file-entry m:full-path="META-INF/signatures.xml"><m:encryption-data/>'
                         b'</m:file-entry></m:manifest>')
        protected_rdf = b'<rdf:Envelope xmlns:rdf="urn:example:rdf" xmlns:e="' + ENC + b'"><e:EncryptedKey/></rdf:Envelope>'
        for raw in (
            fixture(extras=((SIGNATURE, mixed_sig),)),
            fixture(extras=((SIGNATURE, SIG), ("META-INF/extra.rdf", protected_rdf))),
            fixture(extras=((SIGNATURE, SIG),), changes={MANIFEST: lambda _: protected_ref}),
            fixture(extras=((SIGNATURE, SIG),), changes={HEADER: lambda data: data.replace(b"<hh:head ", b'<hh:head writeProtected="1" ')}),
            fixture(extras=((SIGNATURE, SIG), ("META-INF/encryption.xml", b"<other/>"))),
            fixture(extras=((SIGNATURE, SIG), ("META-INF/rights.xml", b'<rights xmlns="urn:vendor:policy"/>'))),
            fixture(extras=((SIGNATURE, SIG), ("ViewText/section0.xml", b"<other/>"))),
        ):
            with self.subTest(raw_length=len(raw)), self.assertRaisesRegex(ValueError, "보호|암호"):
                unsigned_hwpx(raw)

    def test_legacy_consumers_still_refuse_crypto_names(self):
        original = fixture(extras=((SIGNATURE, SIG),))
        with self.assertRaises(ValueError):
            review.body_sections(review.archive(BytesIO(original)))
        with self.assertRaises(ValueError):
            draft.parts_from(original)


if __name__ == "__main__":
    unittest.main()

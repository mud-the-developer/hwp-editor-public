"""Subprocess consumer tests for evidence-backed, fresh HWPX report copies."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / ".agents/skills/hwpx-edit/scripts/hwp_cli.py"
sys.path.insert(0, str(ROOT / "scripts"))
from hwp_blank_document import blank_document

SECTION = "Contents/section0.xml"
HEADER = "Contents/header.xml"
PREVIEW = "Preview/PrvText.txt"
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
SOURCES = ("자료/계측.txt", "회의.md")
QUOTES = ("두 차례 시험에서 28건을 확인했다.", "재검토 기한은 4월 15일이다.")
SHADOW = "선택하지 않은 자료.txt"
FORM = ("사업 점검 보고서", "관측 결과 초안", "변경 금지: 기준표", "승인된 기준 20건",
        "일정 초안", "결재란")
DRAFT = ("시험 두 차례에서 28건을 확인했다.", "기록된 수치는 <28건> & 두 차례 시험이다.",
         "4월 15일까지 재검토하기로 했다.")


def digest(data):
    return sha256(data).hexdigest()


def child(node, path):
    match = node.find(path)
    assert match is not None, path
    return match


def form(*, title=FORM[0], signed=False, flow=False):
    """Keep real blank package/layout parts and add nonadjacent, styled body slots."""
    data = BytesIO()
    with zipfile.ZipFile(BytesIO(blank_document())) as source, zipfile.ZipFile(data, "w") as target:
        for member in source.infolist():
            raw = source.read(member)
            if member.filename == HEADER:
                head = ET.fromstring(raw)
                refs = child(head, HH + "refList")
                for collection, attrs in (
                    ("charProperties", {"id": "1", "height": "1200"}),
                    ("paraProperties", {"id": "1"}),
                    ("styles", {"id": "1", "name": "일정 본문", "engName": "Schedule",
                                "charPrIDRef": "1", "paraPrIDRef": "1"}),
                    ("styles", {"id": "2", "name": "고정 제목", "engName": "Locked Heading",
                                "lockForm": "1"}),
                ):
                    group = child(refs, HH + collection)
                    style = deepcopy(group[0])
                    style.attrib.update(attrs)
                    if collection == "paraProperties":
                        child(style, HH + "align").set("horizontal", "CENTER")
                        if flow:
                            child(style, HH + "margin/{http://www.hancom.co.kr/hwpml/2011/core}left").set("value", "7200")
                    group.append(style)
                    group.set("itemCnt", str(len(group)))
                raw = ET.tostring(head, encoding="utf-8")
            elif member.filename == SECTION:
                section = ET.fromstring(raw)
                body = section[1]
                section.remove(section[-1])
                for i, text in enumerate((title, *FORM[1:])):
                    para = section[i] if i < 2 else deepcopy(body)
                    para.set("id", str(i))
                    if flow:
                        para.attrib.update(pageBreak=str(int(i == 1)), columnBreak=str(int(i == 4)))
                    child(para, f"{HP}run/{HP}t").text = text
                    if i in (2, 5):
                        para.set("styleIDRef", "2")
                    if i == 3:
                        cell_para = deepcopy(para)
                        cell_para.set("id", "6")
                        run = child(para, HP + "run")
                        run.remove(child(run, HP + "t"))
                        table = ET.SubElement(run, HP + "tbl", id="7", rowCnt="1", colCnt="1", borderFillIDRef="1")
                        row = ET.SubElement(table, HP + "tr")
                        cell = ET.SubElement(row, HP + "tc", borderFillIDRef="1")
                        ET.SubElement(cell, HP + "subList").append(cell_para)
                        ET.SubElement(cell, HP + "cellAddr", rowAddr="0", colAddr="0")
                        ET.SubElement(cell, HP + "cellSpan", rowSpan="1", colSpan="1")
                        ET.SubElement(cell, HP + "cellSz", width="30000", height="1500")
                    if i == 4:
                        para.attrib.update(styleIDRef="1", paraPrIDRef="1")
                        child(para, HP + "run").set("charPrIDRef", "1")
                    if i >= 2:
                        section.append(para)
                raw = ET.tostring(section, encoding="utf-8")
            target.writestr(member, raw)
        if signed:
            target.writestr("META-INF/signatures.xml", '<Signature xmlns="http://www.w3.org/2000/09/xmldsig#"/>')
    return data.getvalue()


def text(node):
    return "".join(t.text or "" for t in node.iter(HP + "t"))


class ReportSkillCliCase(unittest.TestCase):
    make_form = staticmethod(form)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.root = base / "workspace"
        self.root.mkdir()
        self.entry = base / ENTRY.name
        self.entry.write_bytes(ENTRY.read_bytes())
        self.template = self.root / "보고서 양식.hwpx"
        self.output = self.root / "검토 초안.hwpx"
        self.original = self.make_form()
        self.template.write_bytes(self.original)
        self.material = (("계측 기록\n" + QUOTES[0] + "\n").encode(), (QUOTES[1] + "\n").encode())
        for name, raw in zip(SOURCES, self.material):
            source = self.root / name
            source.parent.mkdir(exist_ok=True)
            source.write_bytes(raw)
        (self.root / SHADOW).write_bytes(self.material[0])

    def snapshot(self):
        return {path.relative_to(self.root): path.read_bytes() if path.is_file() else None
                for path in self.root.rglob("*")}

    def cli(self, command, proposal=None, *, sources=SOURCES, source_sha=None, result_sha=None, ok=True):
        args = [sys.executable, "-I", "-B", str(self.entry), "--workspace", str(self.root),
                "--editor-root", str(ROOT), command]
        for source in sources:
            args.extend(("--source", source))
        if command == "report-save":
            assert source_sha is not None and result_sha is not None
            args.extend(("--output", self.output.name, "--expect-sha256", source_sha,
                         "--expect-result-sha256", result_sha))
        payload = b"" if proposal is None else json.dumps(proposal, ensure_ascii=False).encode("utf-8")
        proc = subprocess.run([*args, "--", self.template.name], input=payload,
                              cwd=self.root, capture_output=True, timeout=15)
        if not ok:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        return json.loads(proc.stdout)

    def proposal(self, intake):
        def paragraph(value, source, locator, quote):
            return {"text": value, "evidence": [{"file": source, "locator": locator, "quote": quote}]}

        return {
            "schema": "hwpx-report-proposal-v1",
            "template_sha256": intake["source_sha256"],
            "sources": {row["file"]: row["sha256"] for row in intake["sources"]},
            "sections": [
                {"slot": "p1", "paragraphs": [paragraph(value, SOURCES[0], "L2", QUOTES[0]) for value in DRAFT[:2]]},
                {"slot": "p4", "paragraphs": [paragraph(DRAFT[2], SOURCES[1], "L1", QUOTES[1])]},
            ],
        }

    def reject(self, command, proposal=None, **kwargs):
        before = self.snapshot()
        self.cli(command, proposal, ok=False, **kwargs)
        self.assertEqual(self.snapshot(), before)


class ReportSkillCliTests(ReportSkillCliCase):
    def test_review_and_save_two_disjoint_slots_in_a_fresh_copy(self):
        original_files = self.snapshot()
        intake = self.cli("report-inspect")
        self.assertEqual(intake["template"], self.template.name)
        self.assertEqual(intake["source_sha256"], digest(self.original))
        slots = {row["slot"]: row for row in intake["sections"]}
        self.assertEqual([slots[f"p{i}"]["text"] for i in range(len(FORM))], list(FORM))
        self.assertEqual({slot for slot, row in slots.items() if row["writable"]}, {"p1", "p4"})
        self.assertEqual(slots["p4"]["style_id"], "1")
        sources = {row["file"]: row for row in intake["sources"]}
        self.assertEqual(set(sources), set(SOURCES))
        for name, raw, locator, quote in zip(SOURCES, self.material, ("L2", "L1"), QUOTES):
            self.assertEqual(sources[name]["sha256"], digest(raw))
            self.assertIn({"locator": locator, "text": quote}, sources[name]["excerpts"])
        self.assertEqual(self.snapshot(), original_files)

        proposal = self.proposal(intake)
        preview = self.cli("report-preview", proposal)
        self.assertEqual(preview["source_sha256"], digest(self.original))
        self.assertRegex(preview["sha256"], r"^[0-9a-f]{64}$")
        self.assertNotEqual(preview["sha256"], preview["source_sha256"])
        self.assertEqual({change["slot"]: (change["before"], change["after"]) for change in preview["changes"]},
                         {"p1": ([FORM[1]], list(DRAFT[:2])), "p4": ([FORM[4]], [DRAFT[2]])})
        self.assertEqual(self.snapshot(), original_files)

        saved = self.cli("report-save", proposal, source_sha=preview["source_sha256"], result_sha=preview["sha256"])
        candidate = self.output.read_bytes()
        self.assertEqual(Path(saved["path"]).resolve(), self.output)
        self.assertEqual(saved["source_sha256"], preview["source_sha256"])
        self.assertEqual(saved["sha256"], digest(candidate))
        self.assertEqual(saved["sha256"], preview["sha256"])
        published = {**original_files, Path(self.output.name): candidate}
        if os.name != "nt":
            lock = Path(".hwpreview", "locks", self.template.name, "writer.lock")
            published.update({p: None for p in lock.parents if p != Path(".")})
            published[lock] = b""
        self.assertEqual(self.snapshot(), published)
        self.assert_preserved(candidate)

    def assert_preserved(self, candidate):
        with zipfile.ZipFile(BytesIO(self.original)) as before, zipfile.ZipFile(BytesIO(candidate)) as after:
            self.assertEqual(set(after.namelist()), set(before.namelist()))
            for name in set(before.namelist()) - {SECTION, PREVIEW}:
                self.assertEqual(after.read(name), before.read(name), name)
            form_xml = ET.fromstring(before.read(SECTION))
            result_xml = ET.fromstring(after.read(SECTION))
            expected = [FORM[0], *DRAFT[:2], FORM[2], FORM[3], DRAFT[2], FORM[5]]
            self.assertEqual([text(node) for node in result_xml], expected)
            self.assertEqual(after.read(PREVIEW).decode("utf-8").splitlines(), expected)
            self.assertEqual(result_xml.attrib, form_xml.attrib)
            for i, j in ((0, 0), (2, 3), (3, 4), (5, 6)):
                self.assertEqual(ET.tostring(result_xml[j]), ET.tostring(form_xml[i]))
            for i, j in ((1, 1), (1, 2), (4, 5)):
                for attr in ("styleIDRef", "paraPrIDRef"):
                    self.assertEqual(result_xml[j].attrib[attr], form_xml[i].attrib[attr])
                self.assertEqual(child(result_xml[j], HP + "run").attrib, child(form_xml[i], HP + "run").attrib)

    def test_refuses_stale_pins_and_occupied_output(self):
        proposal = self.proposal(self.cli("report-inspect"))
        preview = self.cli("report-preview", proposal)
        pins = {"source_sha": preview["source_sha256"], "result_sha": preview["sha256"]}
        for pin, value in pins.items():
            with self.subTest(pin=pin):
                wrong = digest(b"not the reviewed bytes")
                self.assertNotEqual(wrong, value)
                self.reject("report-save", proposal, **(pins | {pin: wrong}))

        self.output.write_bytes(self.original)
        self.reject("report-save", proposal, **pins)
        self.output.unlink()
        source = self.root / SOURCES[0]
        source.write_bytes(self.material[0] + "\n추가된 기록\n".encode())
        self.reject("report-save", proposal, **pins)
        source.write_bytes(self.material[0])
        self.template.write_bytes(form(title="다른 편집자가 바꾼 양식"))
        self.reject("report-preview", proposal)
        self.reject("report-save", proposal, **pins)

    def test_vacant_runs_are_writable_only_outside_locked_styles_and_fields(self):
        def vacant_form(protect):
            out = BytesIO()
            with zipfile.ZipFile(BytesIO(self.original)) as src, zipfile.ZipFile(out, "w") as dest:
                for info in src.infolist():
                    raw = src.read(info)
                    if info.filename == SECTION:
                        section = ET.fromstring(raw)
                        for i in (1, 2):
                            run = child(section[i], HP + "run")
                            run.remove(child(run, HP + "t"))
                        if protect:
                            for i, tag in ((0, "fieldBegin"), (2, "fieldEnd")):
                                ctrl = ET.SubElement(child(section[i], HP + "run"), HP + "ctrl")
                                ET.SubElement(ctrl, HP + tag)
                        raw = ET.tostring(section, encoding="utf-8")
                    dest.writestr(info, raw)
            return out.getvalue()

        self.template.write_bytes(vacant_form(False))
        intake = self.cli("report-inspect")
        self.assertTrue(intake["sections"][1]["writable"])
        self.assertFalse(intake["sections"][2]["writable"])
        proposal = self.proposal(intake)
        preview = self.cli("report-preview", proposal)
        self.cli("report-save", proposal, source_sha=intake["source_sha256"], result_sha=preview["sha256"])
        with zipfile.ZipFile(self.output) as saved:
            self.assertIn(DRAFT[0], [text(p) for p in ET.fromstring(saved.read(SECTION))])
        self.template.write_bytes(vacant_form(True))
        protected = self.cli("report-inspect")
        self.assertFalse(protected["sections"][1]["writable"])
        self.reject("report-preview", self.proposal(protected))

    def test_two_figures_keep_form_styles_native_tables_and_automatic_numbers(self):
        self.original = form(flow=True)
        self.template.write_bytes(self.original)
        # Produce an actual, decodable landscape PNG for both independently cited figures.
        import fitz
        pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 24), False)
        pixmap.clear_with(255)
        png = pixmap.tobytes("png")
        (self.root / "절차.png").write_bytes(png)
        proposal = self.proposal(self.cli("report-inspect"))
        for section in proposal["sections"]:
            section["figure"] = {"file": "절차.png", "sha256": digest(png), "caption": "기록 확인 절차",
                                 "evidence": section["paragraphs"][0]["evidence"]}
        preview = self.cli("report-preview", proposal)
        first = proposal["sections"][0]["figure"]
        first["caption"] = "근거에 없는 9999건"
        self.reject("report-preview", proposal)
        first["caption"] = "기록 확인 절차"
        self.cli("report-save", proposal, source_sha=preview["source_sha256"], result_sha=preview["sha256"])
        with zipfile.ZipFile(self.template) as original, zipfile.ZipFile(self.output) as new:
            self.assertEqual(new.read(HEADER), original.read(HEADER))
            form_body = ET.fromstring(original.read(SECTION))
            body = ET.fromstring(new.read(SECTION))
            self.assertEqual(ET.tostring(next(body.iter(HP + "tbl"))), ET.tostring(next(form_body.iter(HP + "tbl"))))
            figures = [p for p in body if p.find(HP + "run/" + HP + "pic") is not None]
            self.assertEqual([next(p.iter(HP + "autoNum")).get("num") for p in figures], ["1", "2"])
            self.assertEqual([text(p) for p in body if p.get("pageBreak") == "1"], [DRAFT[0]])
            self.assertEqual([text(p) for p in body if p.get("columnBreak") == "1"], [DRAFT[2]])
            self.assertLess(int(next(figures[1].iter(HP + "sz")).get("width")),
                            int(next(figures[0].iter(HP + "sz")).get("width")))
            self.assertEqual({child(next(p.iter(HP + "caption")), HP + "subList/" + HP + "p").get("styleIDRef")
                              for p in figures}, {"0"})
            self.assertTrue(all(n.get("pageBreak", "0") == n.get("columnBreak", "0") == "0"
                                for p in figures for n in p.iter(HP + "p")))
            for host in figures:
                box = next(host.iter(HP + "sz"))
                line = child(host, HP + "linesegarray/" + HP + "lineseg")
                self.assertGreater(int(line.get("vertsize")), int(box.get("height")) + int(next(host.iter(HP + "caption")).get("gap")))
            additions = set(new.namelist()) - set(original.namelist())
            self.assertEqual(sorted(new.read(name) for name in additions), [png, png])

    def test_derived_values_are_recomputed_from_the_paragraphs_own_sources(self):
        proposal = self.proposal(self.cli("report-inspect"))
        para = proposal["sections"][0]["paragraphs"][0]
        para["text"] = "두 번의 동일한 28건 집계를 가정하면 합계는 56건이다."
        self.reject("report-preview", proposal)
        para["calculations"] = [{"op": "sum", "values": ["28", "28"], "result": "56"}]
        preview = self.cli("report-preview", proposal)
        self.assertIn(para["text"], preview["changes"][0]["after"])
        for bad in ({"op": "sum", "values": ["28", "28"], "result": "57"},
                    {"op": "sum", "values": ["4", "52"], "result": "56"}):
            para["calculations"] = [bad]
            self.reject("report-preview", proposal)

    def test_grouped_amounts_are_whole_and_csv_separators_stay_separate(self):
        amount = "합계는 1,000원이다."
        for filename, line, quote, correct, wrong in (
            ("액수.md", amount, amount, "1000원", "0원"),
            ("액수.csv", '수입,"1,000원"', "1,000원", "1,000원", "0원"),
            ("분리.csv", "1,000", "1,000", "0원", "1000원"),
            ("분리.jsonl", "[1,234]", "1,234", "234원", "1234원"),
            ("금액.json", '{"amount":1e6}', "1e6", "1000000원", "6원"),
            ("농도.md", "농도 1.5E-3 mol", "1.5E-3 mol", "0.0015 mol", "3 mol"),
            ("장치.md", "GPU A100 2대", "GPU A100 2대", "A100 GPU 2대", "100대"),
        ):
            with self.subTest(filename=filename):
                sources = [filename]
                (self.root / filename).write_text(line, encoding="utf-8")
                intake = self.cli("report-inspect", sources=sources)
                proposal = self.proposal(intake)
                row = {"text": correct, "evidence": [{"file": filename, "locator": "L1", "quote": quote}]}
                proposal["sections"] = [{"slot": "p1", "paragraphs": [row]}]
                self.assertEqual(self.cli("report-preview", proposal, sources=sources)["changes"][0]["after"], [correct])
                row["text"] = wrong
                self.reject("report-preview", proposal, sources=sources)
                if filename == "액수.md":
                    row["evidence"][0]["quote"] = "000원"
                    self.reject("report-preview", proposal, sources=sources)
                for fragment in {"금액.json": ["6"], "농도.md": ["3"], "장치.md": ["100"]}.get(filename, []):
                    row["evidence"][0]["quote"] = fragment
                    self.reject("report-preview", proposal, sources=sources)

    def test_new_picture_reuses_bracketed_caption_without_copying_its_old_title(self):
        import fitz
        import hwp_template_draft as draft
        from hwp_object_captions import POLICY
        from hwp_report_figure import diagram_donor

        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 20), False)
        pixels.clear_with(255)
        png = pixels.tobytes("png")

        def insert(raw, index, title):
            bounds = [index, index + 1]
            donor = diagram_donor(raw, bounds, ["각 절의 본문"], png, title)
            return draft.compose(raw, donor, {"target_range": bounds, "payload_ranges": [[0, 2]],
                                              "caption_policy": POLICY}, report_slot=True)[0]

        first = insert(self.original, 1, "이전 절차")
        for left, right in (("<", ">"), ("[", "]"), ("〈", "〉"), ("「", "」"), ("【", "】")):
            with self.subTest(delimiter=left+right):
                parts = draft.parts_from(first)
                section = ET.fromstring(parts[SECTION])
                cap = next(section.iter(HP + "caption"))
                lead, tail = list(cap.iter(HP + "t"))
                lead.text, tail.text = left + "그림 ", right + " 이전 절차"
                parts[SECTION] = draft._xml(section)
                both = insert(draft._zip(first, parts, []), 5, "새 검토 절차")
                rendered_text = draft.texts(list(ET.fromstring(draft.parts_from(both)[SECTION])))
                self.assertIn(left + "그림 1" + right + " 이전 절차", rendered_text)
                self.assertIn(left + "그림 2" + right + " 새 검토 절차", rendered_text)

    def test_refuses_protected_slots_bad_templates_and_invalid_evidence(self):
        proposal = self.proposal(self.cli("report-inspect"))
        preview = self.cli("report-preview", proposal)
        pins = {"source_sha": preview["source_sha256"], "result_sha": preview["sha256"]}
        for slot in ("p2", "p3"):
            with self.subTest(slot=slot):
                wrong = deepcopy(proposal)
                wrong["sections"][0]["slot"] = slot
                self.reject("report-preview", wrong)
        for field, value in (("file", SHADOW), ("locator", "L1"), ("quote", "두 차례 시험에서 29건을 확인했다.")):
            with self.subTest(evidence=field):
                wrong = deepcopy(proposal)
                wrong["sections"][0]["paragraphs"][0]["evidence"][0][field] = value
                self.reject("report-save", wrong, **pins)
        self.reject("report-preview", proposal, sources=SOURCES[:1])

        self.template.write_bytes(b"not an HWPX package")
        self.reject("report-inspect")
        self.reject("report-save", proposal, **pins)

    def test_binary_hwp_form_is_authorable_without_touching_the_ole_file(self):
        from test_hwp_binary_copy import TEXT, sample_hwp, with_flags

        self.template = self.root / "서명표식 양식.hwp"
        binary = with_flags(sample_hwp(), 1 << 7)
        self.template.write_bytes(binary)
        inventory = self.cli("report-inspect")
        self.assertEqual(inventory["copy"], {"source_format": "hwp5", "source_signature_detected": True,
                                             "output_format": "hwpx", "output_signed": False})
        self.assertEqual(inventory["source_sha256"], digest(binary))
        slot, = [row["slot"] for row in inventory["sections"] if row["writable"] and row["text"] == TEXT[1]]
        proposal = self.proposal(inventory)
        proposal["sections"] = [{"slot": slot, "paragraphs": proposal["sections"][0]["paragraphs"]}]
        preview = self.cli("report-preview", proposal)
        self.assertFalse(self.output.exists())
        saved = self.cli("report-save", proposal, source_sha=digest(binary), result_sha=preview["sha256"])
        self.assertEqual(self.template.read_bytes(), binary)
        self.assertEqual(digest(self.output.read_bytes()), saved["sha256"])
        self.assertEqual(saved["sha256"], preview["sha256"])
        with zipfile.ZipFile(self.output) as archive:
            section = ET.fromstring(archive.read(SECTION))
            self.assertEqual([text(p) for p in section], [TEXT[0], *DRAFT[:2], TEXT[2]])
        # The same original can be selected solely as evidence; bind the OLE bytes, not the converted ZIP.
        self.template = self.output
        evidence, = self.cli("report-inspect", sources=("서명표식 양식.hwp",))["sources"]
        self.assertEqual(evidence["sha256"], digest(binary))
        self.assertIn(TEXT[1], [row["text"] for row in evidence["excerpts"]])

    def test_signed_form_remains_identical_and_only_the_unsigned_draft_is_published(self):
        signed = form(signed=True)
        self.template.write_bytes(signed)
        before = self.snapshot()
        intake = self.cli("report-inspect")
        self.assertEqual(intake["source_sha256"], digest(signed))
        self.assertTrue(intake["copy"]["source_signature_detected"])
        proposal = self.proposal(intake)
        preview = self.cli("report-preview", proposal)
        self.assertEqual(self.snapshot(), before)
        pins = {"source_sha": digest(signed), "result_sha": preview["sha256"]}
        # The body has not changed, but substituting the unsigned original breaks the approval.
        self.template.write_bytes(self.original)
        self.reject("report-save", proposal, **pins)
        self.template.write_bytes(signed)
        result = self.cli("report-save", proposal, **pins)
        self.assertFalse(result["copy"]["output_signed"])
        self.assertEqual(result["source_sha256"], digest(self.template.read_bytes()))
        self.assertEqual(self.template.read_bytes(), signed)
        candidate = self.output.read_bytes()
        self.assertEqual(digest(candidate), preview["sha256"])
        self.assert_preserved(candidate)  # Same package members as the original unsigned form; no signature.
        self.reject("report-save", proposal, **pins)


if __name__ == "__main__":
    unittest.main()

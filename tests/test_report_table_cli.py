"""Consumer tests for editable report tables, using a real HWPX package and native cell geometry."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
import zipfile

from test_report_skill_cli import HEADER, HH, HP, PREVIEW, ROOT, SECTION, ReportSkillCliCase, child, digest, form, text


HEADER_ROW = ('측정 항목', '수량 (건)')
NOTE_ROW = ('비고', '실측값만 기입')
RECORDS = (('가동', '11'), ('대기', '7'), ('점검', '4'), ('수리', '3'), ('완료', '9'))


def table_form(change=None):
    """Three empty report rows between a fixed heading and a fixed note. Column styles differ."""
    raw = form()
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(raw)) as src, zipfile.ZipFile(out, 'w') as dst:
        for member in src.infolist():
            data = src.read(member)
            if member.filename == HEADER:
                header = ET.fromstring(data)
                fills = child(header, HH + 'refList/' + HH + 'borderFills')
                border = deepcopy(fills[0])
                border.set('id', '2')
                for side in ('leftBorder', 'rightBorder', 'topBorder', 'bottomBorder'):
                    child(border, HH + side).set('type', 'SOLID')
                fills.append(border)
                fills.set('itemCnt', str(len(fills)))
                data = ET.tostring(header, encoding='utf-8')
            elif member.filename == SECTION:
                section = ET.fromstring(data)
                table = child(section[3], HP + 'run/' + HP + 'tbl')
                table.remove(child(table, HP + 'tr'))
                table.attrib.update(rowCnt='5', colCnt='2', lock='0', repeatHeader='1', cellSpacing='0', noAdjust='0')
                ET.SubElement(table, HP + 'sz', width='28000', height='6500', widthRelTo='ABSOLUTE', heightRelTo='ABSOLUTE', protect='0')
                ET.SubElement(table, HP + 'pos', treatAsChar='1', affectLSpacing='1', vertRelTo='PARA', horzRelTo='PARA')
                margin = {'left': '200', 'right': '200', 'top': '100', 'bottom': '100'}
                ET.SubElement(table, HP + 'inMargin', margin)
                for r, values in enumerate((HEADER_ROW, ('', ''), ('', ''), ('', ''), NOTE_ROW)):
                    row = ET.SubElement(table, HP + 'tr')
                    for c, value in enumerate(values):
                        cell = ET.SubElement(row, HP + 'tc', name='', header=str(int(r == 0)), hasMargin='1', protect='0', editable='0', borderFillIDRef='2')
                        body = ET.SubElement(cell, HP + 'subList', id='', textDirection='HORIZONTAL', lineWrap='BREAK', vertAlign='CENTER', linkListIDRef='0', linkListNextIDRef='0', hasTextRef='0', hasNumRef='0', textWidth='0', textHeight='0')
                        p = ET.SubElement(body, HP + 'p', id=str(100 + 2 * r + c), styleIDRef=str(c), paraPrIDRef=str(c), pageBreak='0', columnBreak='0')
                        run = ET.SubElement(p, HP + 'run', charPrIDRef=str(c))
                        ET.SubElement(run, HP + 't').text = value
                        lines = ET.SubElement(p, HP + 'linesegarray')
                        ET.SubElement(lines, HP + 'lineseg', textpos='0', vertpos='0', vertsize='1000', textheight='1000', baseline='850', spacing='600', horzpos='0', horzsize='11000', flags='393216')
                        ET.SubElement(cell, HP + 'cellAddr', rowAddr=str(r), colAddr=str(c))
                        ET.SubElement(cell, HP + 'cellSpan', rowSpan='1', colSpan='1')
                        ET.SubElement(cell, HP + 'cellSz', width=('16000', '12000')[c], height='1300')
                        ET.SubElement(cell, HP + 'cellMargin', margin)
                if change is not None:
                    change(section, table)
                data = ET.tostring(section, encoding='utf-8')
            dst.writestr(member, data)
    return out.getvalue()


class ReportTableCliTests(ReportSkillCliCase):
    make_form = staticmethod(table_form)
    sheet = '현장.csv'

    def setUp(self):
        super().setUp()
        (self.root / self.sheet).write_text('항목,수량\n' + ''.join(f'{label},{n}\n' for label, n in RECORDS), encoding='utf-8')

    def manuscript(self, n=5, band=(1, 4)):
        inspected = self.cli('report-inspect', sources=[self.sheet])
        target, = inspected['tables']
        records = [{'cells': list(cells), 'evidence': [{'file': self.sheet, 'locator': f'L{i + 2}', 'quote': ','.join(cells)}]}
                   for i, cells in enumerate(RECORDS[:n])]
        return inspected, {'schema': 'hwpx-report-proposal-v1', 'template_sha256': inspected['source_sha256'],
                           'sources': {self.sheet: inspected['sources'][0]['sha256']}, 'sections': [],
                           'tables': [{'table': target['table'], 'band': list(band), 'records': records}]}

    def publish(self, proposal):
        before = self.snapshot()
        preview = self.cli('report-preview', proposal, sources=[self.sheet])
        self.assertEqual(self.snapshot(), before)
        receipt = self.cli('report-save', proposal, sources=[self.sheet], source_sha=preview['source_sha256'], result_sha=preview['sha256'])
        self.assertTrue(receipt['written'])
        self.assertEqual(Path(receipt['path']), self.output)
        self.assertEqual(self.template.read_bytes(), self.original)
        self.assertEqual(digest(self.output.read_bytes()), preview['sha256'])
        self.assertEqual(receipt['tables'], preview['tables'])
        return receipt

    @staticmethod
    def grid(section):
        return next(section.iter(HP + 'tbl')).findall(HP + 'tr')

    def test_native_rows_grow_shrink_and_preserve_fixed_content_and_styles(self):
        for n in (5, 2, 3):
            with self.subTest(records=n):
                self.output = self.root / f'{n}건.hwpx'
                inventory, proposal = self.manuscript(n)
                target, = inventory['tables']
                self.assertEqual(target['table'], 'p3.t0')
                self.assertEqual([run['rows'] for run in target['blank_runs']], [[1, 4]])
                receipt = self.publish(proposal)['tables'][0]
                self.assertEqual(receipt['rows'], [5, n + 2])
                self.assertEqual(receipt['height'], [6500, 1300 * (n + 2)])
                self.assertEqual(receipt['after'], [list(r) for r in RECORDS[:n]])
                with zipfile.ZipFile(self.template) as src, zipfile.ZipFile(self.output) as dst:
                    self.assertEqual(src.namelist(), dst.namelist())
                    for name in set(src.namelist()) - {SECTION, PREVIEW}:
                        self.assertEqual(src.read(name), dst.read(name), name)
                    old, new = (ET.fromstring(z.read(SECTION)) for z in (src, dst))
                    self.assertEqual([ET.tostring(p) for i, p in enumerate(old) if i != 3],
                                     [ET.tostring(p) for i, p in enumerate(new) if i != 3])
                    rows, original = self.grid(new), self.grid(old)
                    self.assertEqual(ET.tostring(rows[0]), ET.tostring(original[0]))
                    self.assertEqual([tuple(text(cell) for cell in row) for row in rows],
                                     [HEADER_ROW, *RECORDS[:n], NOTE_ROW])
                    seen = set()
                    for i, row in enumerate(rows):
                        for j, cell in enumerate(row):
                            self.assertEqual(child(cell, HP + 'cellAddr').attrib, {'rowAddr': str(i), 'colAddr': str(j)})
                            proto = original[0 if i == 0 else -1 if i == len(rows)-1 else 1][j]
                            self.assertEqual(cell.attrib, proto.attrib)
                            for tag in ('cellSz', 'cellMargin', 'cellSpan'):
                                self.assertEqual(child(cell, HP + tag).attrib, child(proto, HP + tag).attrib)
                            p, old_p = (child(c, HP + 'subList/' + HP + 'p') for c in (cell, proto))
                            self.assertEqual({k: v for k, v in p.attrib.items() if k != 'id'},
                                             {k: v for k, v in old_p.attrib.items() if k != 'id'})
                            self.assertEqual(child(p, HP + 'run').attrib, child(old_p, HP + 'run').attrib)
                            self.assertNotIn(p.attrib['id'], seen)
                            seen.add(p.attrib['id'])
                    for j, cell in enumerate(rows[-1]):
                        child(cell, HP + 'cellAddr').set('rowAddr', '4')
                        self.assertEqual(ET.tostring(cell), ET.tostring(original[-1][j]))
                    self.assertIn(RECORDS[n-1][0], dst.read(PREVIEW).decode('utf-8'))

    def test_partial_band_preserves_an_adjacent_same_style_required_blank(self):
        _, proposal = self.manuscript(1, band=(1, 3))
        proposal['sections'] = [{'slot': 'p1', 'paragraphs': [
            {'text': '가동 현황을 확인했다.', 'evidence': [{'file': self.sheet, 'locator': 'L2', 'quote': '가동'}]},
            {'text': '가동 건수는 11건이다.', 'evidence': [{'file': self.sheet, 'locator': 'L2', 'quote': '가동,11'}]}]}]
        self.publish(proposal)
        with zipfile.ZipFile(self.template) as src, zipfile.ZipFile(self.output) as dst:
            old = self.grid(ET.fromstring(src.read(SECTION)))
            section = ET.fromstring(dst.read(SECTION))
            self.assertIn('가동 건수는 11건이다.', [text(p) for p in section])
            new = self.grid(section)
            self.assertEqual([tuple(map(text, row)) for row in new], [HEADER_ROW, RECORDS[0], ('', ''), NOTE_ROW])
            for col, cell in enumerate(new[2]):
                child(cell, HP + 'cellAddr').set('rowAddr', '3')
                self.assertEqual(ET.tostring(cell), ET.tostring(old[3][col]))

    def test_merged_heading_and_note_border_move_without_flattening(self):
        def decorated(_section, table):
            heading = table.findall(HP + 'tr')[0]
            heading.remove(heading[1])
            child(heading[0], HP + 'cellSpan').set('colSpan', '2')
            child(heading[0], HP + 'cellSz').set('width', '28000')
            zones = ET.Element(HP + 'cellzoneList')
            ET.SubElement(zones, HP + 'cellzone', startRowAddr='4', endRowAddr='4', startColAddr='0', endColAddr='1', borderFillIDRef='2')
            table.insert(list(table).index(heading), zones)
        self.original = table_form(decorated)
        self.template.write_bytes(self.original)
        _, proposal = self.manuscript()
        self.publish(proposal)
        with zipfile.ZipFile(self.template) as source, zipfile.ZipFile(self.output) as saved:
            old, new = (ET.fromstring(z.read(SECTION)) for z in (source, saved))
            self.assertEqual(ET.tostring(self.grid(old)[0]), ET.tostring(self.grid(new)[0]))
            zone = next(new.iter(HP + 'cellzone'))
            self.assertEqual((zone.get('startRowAddr'), zone.get('endRowAddr')), ('6', '6'))

    def test_fixed_table_height_allows_filling_but_not_growing(self):
        self.original = table_form(lambda _, table: child(table, HP + 'sz').set('protect', '1'))
        self.template.write_bytes(self.original)
        _, too_many = self.manuscript()
        self.reject('report-preview', too_many, sources=[self.sheet])
        _, fits = self.manuscript(3)
        receipt = self.publish(fits)
        self.assertEqual(receipt['tables'][0]['height'], [6500, 6500])

    def test_only_verified_native_total_values_are_changed_in_a_fresh_copy(self):
        def total(_section, table):
            tail = table.findall(HP + 'tr')[-1]
            next(tail[0].iter(HP + 't')).text = '합계'
            next(tail[1].iter(HP + 't')).text = '0'
        self.original = table_form(total)
        self.template.write_bytes(self.original)
        _, proposal = self.manuscript()
        self.reject('report-preview', proposal, sources=[self.sheet])
        totals = [{'row': 4, 'cells': [None, '35']}]
        proposal['tables'][0]['totals'] = totals
        self.reject('report-preview', proposal, sources=[self.sheet])
        totals[0]['cells'][1] = None
        self.reject('report-preview', proposal, sources=[self.sheet])
        totals[0]['cells'][1] = '34'
        self.publish(proposal)
        with zipfile.ZipFile(self.output) as out:
            self.assertEqual(tuple(map(text, self.grid(ET.fromstring(out.read(SECTION)))[-1])), ('합계', '34'))

    def test_unrecognized_numeric_row_cannot_leave_a_stale_aggregate(self):
        cases = [(-1, label, value, (1, 4))
                 for label, value in (('총액', '0'), ('총 금액', '7'), ('합산', '0'), ('', '0'), ('기타', '₩7,000'))]
        cases += [(1, '총액', '0', (2, 4)), (0, '기타', '₩7,000', (1, 4))]
        for index, label, value, band in cases:
            with self.subTest(index=index, label=label):
                def ambiguous(_section, table):
                    cells = table.findall(HP + 'tr')[index]
                    for cell, original in zip(cells, (label, value)):
                        next(cell.iter(HP + 't')).text = original
                self.template.write_bytes(table_form(ambiguous))
                _, proposal = self.manuscript(band=band)
                self.reject('report-preview', proposal, sources=[self.sheet])

        def titled(_section, table):
            rows = table.findall(HP + 'tr')
            for cell in rows[0]:
                cell.set('header', '0')
            next(rows[0][1].iter(HP + 't')).text = '합계'  # A column header, not a footer total.
            next(rows[-1][1].iter(HP + 't')).text = '측정지점 2 포함'  # A fixed note, not an amount.
        self.original = table_form(titled)
        self.template.write_bytes(self.original)
        _, proposal = self.manuscript()
        self.publish(proposal)
        with zipfile.ZipFile(self.output) as saved:
            rows = self.grid(ET.fromstring(saved.read(SECTION)))
            self.assertEqual(text(rows[0][1]), '합계')
            self.assertEqual(text(rows[-1][1]), '측정지점 2 포함')

    def test_refuses_out_of_scope_rows_and_uncited_values_without_saving(self):
        _, proposal = self.manuscript()
        for bad in ([0, 4], [1, 5], [True, 4], [4, 1]):
            with self.subTest(band=bad):
                proposal['tables'][0]['band'] = bad
                self.reject('report-preview', proposal, sources=[self.sheet])
        proposal['tables'][0]['band'] = [1, 4]
        proposal['tables'][0]['records'][0]['cells'][1] = RECORDS[1][1]  # Present in another source row only.
        self.reject('report-save', proposal, sources=[self.sheet], source_sha=digest(self.original), result_sha='0' * 64)
        proposal['tables'][0]['records'][0]['cells'] = ['누락된 열']
        self.reject('report-preview', proposal, sources=[self.sheet])

    def test_protected_fixed_or_formula_tables_are_not_overwritten(self):
        def formula(_section, table):
            run = next(table.findall(HP + 'tr')[-1][1].iter(HP + 'run'))
            begin = ET.SubElement(run, HP + 'ctrl')
            ET.SubElement(begin, HP + 'fieldBegin', id='80', type='FORMULA')
            end = ET.SubElement(run, HP + 'ctrl')
            ET.SubElement(end, HP + 'fieldEnd', beginIDRef='80')
        def wrapped(section, _table):
            for i, tag in ((2, 'fieldBegin'), (4, 'fieldEnd')):
                control = ET.SubElement(child(section[i], HP + 'run'), HP + 'ctrl')
                ET.SubElement(control, HP + tag)
        for change in (
            lambda _, t: t.set('lock', '1'),
            lambda _, t: t.findall(HP + 'tr')[2][0].set('protect', '1'),
            lambda _, t: next(t.findall(HP + 'tr')[2][0].iter(HP + 'p')).set('styleIDRef', '2'),
            lambda _, t: setattr(next(t.findall(HP + 'tr')[2][0].iter(HP + 't')), 'text', '이미 기입한 기록'),
            lambda _, t: child(t.findall(HP + 'tr')[0][0], HP + 'cellSpan').set('rowSpan', '2'),
            lambda _, t: child(t, HP + 'sz').set('protect', '1'),
            formula, wrapped,
        ):
            with self.subTest(change=change):
                self.template.write_bytes(table_form(change))
                _, proposal = self.manuscript()
                self.reject('report-preview', proposal, sources=[self.sheet])

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to reopen the result with the bundled HWP viewer')
    def test_shipped_viewer_reopens_the_result_as_editable_table_cells(self):
        _, proposal = self.manuscript()
        self.publish(proposal)
        script = """
          import {readFileSync} from 'node:fs';
          import {HwpDocument,initSync} from './native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp.js';
          initSync({module:readFileSync('./native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp_bg.wasm')});
          const doc=new HwpDocument(readFileSync(process.argv[1]));
          try {
            const dims=JSON.parse(doc.getTableDimensions(0,3,0));
            const cells=Array.from({length:dims.cellCount},(_,i)=>doc.getTextInCell(0,3,0,i,0,0,100));
            const pages=Array.from({length:doc.pageCount()},(_,i)=>doc.renderPageSvg(i));
            process.stdout.write(JSON.stringify({dims,cells,pages}));
          } finally {doc.free();}
        """
        result = subprocess.run(['node', '--input-type=module', '--eval', script, str(self.output)],
                                cwd=ROOT, capture_output=True, check=True, timeout=15)
        render = json.loads(result.stdout)
        self.assertEqual(render['dims'], {'rowCount': 7, 'colCount': 2, 'cellCount': 14})
        self.assertEqual(render['cells'], [s for row in (HEADER_ROW, *RECORDS, NOTE_ROW) for s in row])
        # The renderer can position each glyph in its own <text> element; XML indentation is not drawn.
        visible = ''.join(''.join(''.join(node.itertext()).split()) for page in render['pages']
                          for node in ET.fromstring(page).iter('{http://www.w3.org/2000/svg}text'))
        self.assertIn('실측값만기입', visible)
        self.assertIn('완료', visible)

"""Inspect and repeat explicitly selected blank rows in a native report table."""

from copy import deepcopy
from dataclasses import dataclass
import re
from itertools import count as integers
import xml.etree.ElementTree as ET

import hwp_report_table_totals as totals
import hwp_review as review
import hwp_template_draft as draft

HP = draft.HP
MAX_ROWS = 256
MAX_COLS = 32
MAX_RECORDS = 200
MAX_CELL_TEXT = 8000
_MAX_DISPLAY_TEXT = 240000
MAX_RECORD_TEXT = 60000
_MAX_MEASURE = 2147483647
_MAX_ID = 4294967295
_IDS = ('id', 'instanceID', 'instid')
_EMPTY_FLAGS = ('0', 'false')
_LOCKS = {'lock', 'locked', 'lockform', 'formlock', 'formlocked', 'protect', 'protected',
          'protectform', 'formprotected', 'readonly', 'writeprotected'}
_STYLE_REFS = {name.casefold() for name in draft.REFS}
_LINKS = {'linklistidref', 'linklistnextidref', 'hastextref', 'hasnumref'}
_NAMES = {'name', 'fieldname', 'href', 'ref', 'target', 'bookmark'}
_TABLE_META = {HP + tag for tag in ('sz', 'pos', 'outMargin', 'inMargin', 'caption',
                                     'cellzoneList', 'cellZoneList', 'shapeComment')}
_CELL_PARTS = {HP + tag for tag in ('subList', 'cellAddr', 'cellSpan', 'cellSz', 'cellMargin')}
_PREVIEW = 'Preview/PrvText.txt'


def _local(name):
    return name.rpartition('}')[2]


def _uint(value, label, low=0, high=_MAX_MEASURE):
    if value is None or not re.fullmatch(r'[0-9]{1,10}', value) or not low <= int(value) <= high:
        raise ValueError(f'{label} 값이 없거나 허용 범위를 벗어났습니다.')
    return int(value)


def _one(node, tag, *, optional=False):
    found = node.findall(HP + tag)
    if len(found) != 1 and not (optional and not found):
        raise ValueError(f'표의 {tag} 요소가 없거나 중복되었습니다.')
    return found[0] if found else None


def _flag(node, name, default='0'):
    return node is not None and node.get(name, default).casefold() not in _EMPTY_FLAGS


def _locked(node):
    return any(_local(k).casefold() in _LOCKS and v.casefold() not in _EMPTY_FLAGS
               for k, v in node.attrib.items())


def _locked_style(paragraph, styles):
    style = styles.get(paragraph.get('styleIDRef'))
    return style is None or _locked(style)


def _mixed(node):
    return (node.text or '').strip() or any((child.tail or '').strip() for child in node)


def _unlinked(node):
    for attr, value in node.attrib.items():
        key = _local(attr).casefold()
        if key in _LINKS:
            if value.casefold() not in ('', *_EMPTY_FLAGS):
                return False
        elif (key in _NAMES or key.endswith(('idref', 'nameref', 'linkref')) and key not in _STYLE_REFS) and value:
            return False
    return True


_FIELDS = {HP + 'fieldBegin', HP + 'fieldEnd'}


def _update_fields(node, stack):
    if node.tag == HP + 'fieldBegin':
        stack.append(node.get('id'))
    elif node.tag == HP + 'fieldEnd':
        if not stack:
            return False
        begin = stack.pop()
        ref = node.get('beginIDRef')
        if begin and ref and begin != ref:
            return False
    return True


def _top_tables(section):
    """Number only direct run objects of top-level paragraphs, in XML order."""
    fields = []
    ambiguous = False
    for index, host in enumerate(section):
        direct = []
        if host.tag == HP + 'p':
            direct = [(run, table) for run in host.findall(HP + 'run')
                      for table in run.findall(HP + 'tbl')]
        direct_tables = {table for _, table in direct}
        in_field = set()
        # A field starting inside an earlier object may still surround this host.
        for node in host.iter():
            if fields and node in direct_tables:
                in_field.add(node)
            if not _update_fields(node, fields):
                ambiguous = True
        for ordinal, (run, table) in enumerate(direct):
            yield f'p{index}.t{ordinal}', index, host, run, table, ambiguous or table in in_field


def _field_rows(table, rows):
    stack = []
    crosses = set()
    indices = {row: index for index, row in enumerate(rows)}
    for child in table:
        under_field = bool(stack)
        for node in child.iter():
            under_field |= node.tag in _FIELDS
            if not _update_fields(node, stack):
                raise ValueError('표 안의 필드 시작과 끝을 확인할 수 없습니다.')
        if (under_field or stack) and child in indices:
            crosses.add(indices[child])
    if stack:
        raise ValueError('표 경계를 넘는 필드가 있어 표를 변경할 수 없습니다.')
    return crosses


def _display(cell):
    return '\n'.join(''.join(''.join(text.itertext()) for run in para.findall(HP + 'run')
                             for text in run.findall(HP + 't'))
                     for para in cell.findall(f'{HP}subList/{HP}p'))


@dataclass
class _Grid:
    rows: list
    cols: int
    addresses: list
    matrix: list
    size: ET.Element
    zones: list
    spacing: int
    width: int
    height: int


def _zones(table, nrows, cols):
    lists = [node for node in table if node.tag in (HP + 'cellzoneList', HP + 'cellZoneList')]
    if not lists:
        return []
    if len(lists) != 1 or _mixed(lists[0]) or len(lists[0]) > nrows * cols:
        raise ValueError('표의 셀 영역 목록이 중복되었거나 올바르지 않습니다.')
    taken = set()
    result = []
    for zone in lists[0]:
        if zone.tag not in (HP + 'cellzone', HP + 'cellZone') or len(zone) or _mixed(zone):
            raise ValueError('표에 확인할 수 없는 셀 영역이 있습니다.')
        top = _uint(zone.get('startRowAddr'), '셀 영역 시작 행', high=nrows - 1)
        bottom = _uint(zone.get('endRowAddr'), '셀 영역 끝 행', low=top, high=nrows - 1)
        left = _uint(zone.get('startColAddr'), '셀 영역 시작 열', high=cols - 1)
        right = _uint(zone.get('endColAddr'), '셀 영역 끝 열', low=left, high=cols - 1)
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                if (r, c) in taken:
                    raise ValueError('표의 셀 영역이 서로 겹쳐 행을 변경할 수 없습니다.')
                taken.add((r, c))
        result.append((zone, top, bottom))
    return result


def _grid(table):
    nrows = _uint(table.get('rowCnt'), '표의 행 수', low=1, high=MAX_ROWS)
    cols = _uint(table.get('colCnt'), '표의 열 수', low=1, high=MAX_COLS)
    rows = table.findall(HP + 'tr')
    if len(rows) != nrows or _mixed(table):
        raise ValueError('표에 선언된 행 수와 실제 직접 행이 일치하지 않습니다.')
    children = list(table)
    first = children.index(rows[0])
    if children[first:] != rows or any(node.tag not in _TABLE_META for node in children[:first]):
        raise ValueError('표에 순서 또는 종류를 확인할 수 없는 요소가 있습니다.')
    size = _one(table, 'sz')
    width = _uint(size.get('width'), '표 너비', low=1)
    height = _uint(size.get('height'), '표 높이', low=1)
    spacing = _uint(table.get('cellSpacing', '0'), '셀 간격')
    occupied = [[False] * cols for _ in rows]
    matrix = [[None] * cols for _ in rows]
    addresses = []
    text_size = 0
    for r, row in enumerate(rows):
        if len(row) > cols or _mixed(row) or any(cell.tag != HP + 'tc' for cell in row):
            raise ValueError(f'{r + 1}행의 직접 셀 구조를 확인할 수 없습니다.')
        last_column = -1
        row_addresses = []
        row_width = 0
        for cell in row:
            addr, span, cell_size = (_one(cell, tag) for tag in ('cellAddr', 'cellSpan', 'cellSz'))
            if any(len(item) or _mixed(item) for item in (addr, span, cell_size)):
                raise ValueError('셀 좌표, 병합 범위 또는 크기 구조가 올바르지 않습니다.')
            if set(addr.attrib) != {'rowAddr', 'colAddr'} or set(span.attrib) != {'rowSpan', 'colSpan'}:
                raise ValueError('표준 셀 주소 또는 병합 범위와 다른 좌표는 변경할 수 없습니다.')
            cell_row = _uint(addr.get('rowAddr'), '셀 행 좌표', high=nrows - 1)
            col = _uint(addr.get('colAddr'), '셀 열 좌표', high=cols - 1)
            if cell_row != r or col <= last_column:
                raise ValueError('실제 행 또는 셀 순서와 표에 기록된 셀 좌표가 일치하지 않습니다.')
            row_span = _uint(span.get('rowSpan'), '셀 병합 행 수', low=1, high=nrows - r)
            col_span = _uint(span.get('colSpan'), '셀 병합 열 수', low=1, high=cols - col)
            row_width += _uint(cell_size.get('width'), '셀 너비', low=1, high=width)
            _uint(cell_size.get('height'), '셀 높이')
            for rr in range(r, r + row_span):
                for cc in range(col, col + col_span):
                    if occupied[rr][cc]:
                        raise ValueError('병합 범위 또는 셀 좌표가 겹칩니다.')
                    occupied[rr][cc] = True
            value = _display(cell)
            text_size += len(value)
            if len(value) > MAX_CELL_TEXT or text_size > _MAX_DISPLAY_TEXT:
                raise ValueError('표의 셀 텍스트가 검사할 수 있는 길이를 넘습니다.')
            matrix[r][col] = value
            row_addresses.append(addr)
            last_column = col
        if row_width > width + max(0, len(row) - 1) * (spacing + 1):
            raise ValueError('한 행의 셀 너비 합계가 표 너비를 넘습니다.')
        addresses.append(row_addresses)
    if any(not all(row) for row in occupied):
        raise ValueError('표의 셀 좌표 또는 병합 범위에 빈 격자가 있습니다.')
    return _Grid(rows, cols, addresses, matrix, size, _zones(table, nrows, cols), spacing, width, height)


def _writable_cell(cell, styles):
    if (any(child.tag not in _CELL_PARTS for child in cell)
            or _mixed(cell) or _flag(cell, 'header')):
        raise ValueError('머리글 셀 또는 일반 텍스트 셀이 아닌 곳은 변경할 수 없습니다.')
    sub = _one(cell, 'subList')
    if len(sub) != 1 or sub[0].tag != HP + 'p' or _mixed(sub):
        raise ValueError('셀은 단일 일반 문단이어야 합니다.')
    para = sub[0]
    run = _one(para, 'run')
    cache = _one(para, 'linesegarray', optional=True)
    if (_mixed(para) or _mixed(run) or any(child not in (run, cache) for child in para)
            or len(run) > 1 or len(run) == 1 and (run[0].tag != HP + 't' or len(run[0]))
            or cache is not None and (_mixed(cache) or
                                      any(c.tag != HP + 'lineseg' or len(c) or _mixed(c) for c in cache))):
        raise ValueError('필드·개체·혼합 서식이 있는 셀은 변경할 수 없습니다.')
    if _locked_style(para, styles) or any(_locked(node) or not _unlinked(node) for node in cell.iter()):
        raise ValueError('이름, 연결 참조 또는 보호된 서식이 있는 셀은 변경할 수 없습니다.')
    return para, run, cache


def _style_key(node):
    return (node.tag, tuple(sorted((k, v) for k, v in node.attrib.items() if k not in (*_IDS, 'rowAddr'))),
            tuple(_style_key(child) for child in node if child.tag not in (HP + 'linesegarray', HP + 't')
                  or child.tag == HP + 't' and child.attrib))


def _cell_height(cell, cache, table_margin):
    cell_size = _one(cell, 'cellSz')
    height = _uint(cell_size.get('height'), '셀 높이')
    own_margin = _one(cell, 'cellMargin', optional=True)
    margin = own_margin if _flag(cell, 'hasMargin', '1' if own_margin is not None else '0') else table_margin
    if margin is None and _flag(cell, 'hasMargin'):
        raise ValueError('개별 셀 여백이 지정되었지만 여백 요소가 없습니다.')
    padding = sum(_uint(margin.get(side, '0'), '셀 여백') for side in ('top', 'bottom')) if margin is not None else 0
    if cache is None or not len(cache):
        return height
    if len(cache) != 1 or _uint(cache[0].get('textpos', '0'), '빈 셀의 줄 시작 위치') != 0:
        raise ValueError('빈 셀에 하나의 기본 줄 높이를 확인할 수 없습니다.')
    line = cache[0]
    extent = (_uint(line.get('vertpos', '0'), '셀 첫 줄 위치') +
              max(_uint(line.get(key, '0'), '빈 셀의 줄 높이') for key in ('vertsize', 'textheight')))
    return max(height, extent + padding)


def _repeat_style(row, styles, table_margin):
    if _locked(row) or _flag(row, 'header') or not _unlinked(row):
        return None
    for node in row.iter():
        for key in _IDS:
            value = node.get(key, '')
            if value:
                _uint(value, '복제할 행 요소의 식별자', high=_MAX_ID)
    height = max((_cell_height(cell, _writable_cell(cell, styles)[2], table_margin) for cell in row), default=0)
    if not 1 <= height <= _MAX_MEASURE:
        return None
    return _style_key(row), height


def _blank_runs(table, grid, styles, total_rows):
    excluded = {0, *total_rows, *_field_rows(table, grid.rows)}
    for _, top, bottom in grid.zones:
        excluded.update(range(top, bottom + 1))
    table_margin = _one(table, 'inMargin', optional=True)
    runs = []
    previous = None
    for index, row in enumerate(grid.rows):
        key = None
        # A valid full-width physical row can be selected only when none of its
        # grid positions are supplied by a vertical span from any fixed row.
        if (index not in excluded and len(row) == grid.cols and grid.matrix[index] == [''] * grid.cols
                and all(cell.find(HP + 'cellSpan').get('rowSpan').lstrip('0') == '1' for cell in row)):
            try:
                key = _repeat_style(row, styles, table_margin)
            except ValueError:
                pass
        if key is not None and key == previous:
            runs[-1][1] = index + 1
        elif key is not None:
            runs.append([index, index + 1, key[1]])
        previous = key
    return runs


def _inspect(section, styles, context):
    name, _, host, run, table, in_field = context
    found = {'table': name, 'rows': None, 'cols': None, 'cells': [], 'blank_runs': [], 'totals': [], 'blocked': None}
    grid = None
    runs = []
    try:
        grid = _grid(table)
        position = _one(table, 'pos', optional=True)
        found.update(rows=len(grid.rows), cols=grid.cols, cells=grid.matrix,
                     fixed_height=(_locked(grid.size) or grid.size.get('heightRelTo', 'ABSOLUTE') != 'ABSOLUTE'
                                   or _flag(table, 'noAdjust')))
        total_rows, blocked = totals.scan(table)
        found['totals'] = total_rows
        if (in_field or any(_locked(node) for node in (section, host, run, table, position) if node is not None)
                or _locked_style(host, styles)):
            raise ValueError('표 또는 표를 담은 문단이 잠겨 있거나 필드 범위 안에 있습니다.')
        if blocked:
            raise ValueError(blocked)
        runs = _blank_runs(table, grid, styles, total_rows)
        if not runs:
            raise ValueError('반복할 수 있는 동일 서식의 빈 데이터 행이 없습니다. 머리글, 고정 행 및 보호된 행은 제외됩니다.')
        found['blank_runs'] = [{'rows': item[:2]} for item in runs]
    except ValueError as error:
        found['blocked'] = str(error)
    return found, grid, runs


def inventory(section, styles) -> list[dict]:
    """Return display values by grid coordinate; merged continuations are None."""
    return [_inspect(section, styles, context)[0] for context in _top_tables(section)]


def _record_input(records, cols):
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_RECORDS:
        raise ValueError(f'빈 반복 행에 넣을 데이터는 1~{MAX_RECORDS}행이어야 합니다.')
    characters = 0
    for record in records:
        if (not isinstance(record, list) or len(record) != cols or
                not all(isinstance(s, str) and len(s) <= MAX_CELL_TEXT and review.single_line_xml_text(s) for s in record)):
            raise ValueError(f'각 데이터 행에는 표의 열 수와 같은 {cols}개의 한 줄 셀 값이 필요합니다.')
        if not any(value.strip() for value in record):
            raise ValueError('모든 셀이 비어 있는 데이터 행은 넣을 수 없습니다.')
        characters += sum(map(len, record))
    if characters > MAX_RECORD_TEXT:
        raise ValueError(f'표 데이터가 총 {MAX_RECORD_TEXT}자를 넘습니다.')


def _set_text(anchor, value):
    paragraph, run, cache = anchor
    if len(run):
        run[0].text = value or None
    elif value:
        ET.SubElement(run, HP + 't').text = value
    if cache is not None:
        paragraph.remove(cache)


def _fresh_ids(section):
    used = set()
    for node in section.iter():
        for key in _IDS:
            value = node.get(key, '')
            if re.fullmatch(r'[0-9]{1,10}', value):
                used.add(int(value))
    return (str(identifier) for identifier in integers(1) if identifier not in used)


def _copy_row(exemplar, identifiers):
    row = deepcopy(exemplar)
    for node in row.iter():
        for key in _IDS:
            if not node.get(key):  # The subList's empty id sentinel is not an identity.
                continue
            node.set(key, next(identifiers))
    return row


def _resize_inline_host(host, table, grid, new_height):
    pos = _one(table, 'pos', optional=True)
    if not _flag(pos, 'treatAsChar') or grid.height == new_height:
        return
    # Replacing a measured object line is safe only if it has no peer objects
    # or other inline content. Do not guess which line owns the control.
    for run in host.findall(HP + 'run'):
        if _mixed(run) or any(child is not table and child.tag != HP + 'secPr' and not (
                child.tag == HP + 'ctrl' and len(child) == 1 and child[0].tag == HP + 'colPr'
                or child.tag == HP + 't' and not len(child) and not child.text) for child in run):
            raise ValueError('다른 인라인 내용과 같은 문단에 있는 표는 크기를 변경할 수 없습니다.')
    cache = _one(host, 'linesegarray', optional=True)
    if _mixed(host) or any(child.tag not in (HP + 'run', HP + 'linesegarray') for child in host):
        raise ValueError('표를 담은 문단의 줄 높이를 확인할 수 없습니다.')
    if cache is not None and (len(cache) > 1 or _mixed(cache) or
                              any(line.tag != HP + 'lineseg' or len(line) or _mixed(line) for line in cache)):
        raise ValueError('여러 줄에 걸친 인라인 표의 높이를 안전하게 변경할 수 없습니다.')
    delta = new_height - grid.height
    margin = _one(table, 'outMargin', optional=True)
    padding = sum(_uint(margin.get(side, '0'), '표 바깥 여백') for side in ('top', 'bottom')) if margin is not None else 0
    footprint = new_height + padding
    if not 1 <= footprint <= _MAX_MEASURE:
        raise ValueError('인라인 표와 바깥 여백이 허용 높이를 넘습니다.')
    if cache is None:
        cache = ET.SubElement(host, HP + 'linesegarray')
    if not len(cache):
        if table.find(HP + 'caption') is not None:
            raise ValueError('줄 안내가 없는 인라인 표의 캡션 높이를 확인할 수 없습니다.')
        ET.SubElement(cache, HP + 'lineseg', textpos='0', vertpos='0', vertsize=str(footprint),
                      textheight=str(footprint), baseline=str(new_height), spacing='0',
                      horzpos='0', horzsize=str(grid.width), flags='393216')
        return
    line = cache[0]
    if _uint(line.get('textpos', '0'), '인라인 표 줄의 시작 위치') != 0:
        raise ValueError('인라인 표 줄의 시작 위치를 확인할 수 없습니다.')
    old_height = _uint(line.get('vertsize'), '인라인 표 줄 높이', low=1)
    if old_height < grid.height and table.find(HP + 'caption') is not None:
        raise ValueError('인라인 표 캡션이 차지하는 줄 높이를 확인할 수 없습니다.')
    measures = {key: max(footprint, _uint(line.get(key, str(old_height)), '인라인 표 줄 높이') + delta)
                for key in ('vertsize', 'textheight')}
    measures['baseline'] = min(measures['vertsize'], max(new_height, _uint(line.get('baseline', '0'), '인라인 표 기준선') + delta))
    if max(measures.values()) > _MAX_MEASURE:
        raise ValueError('인라인 표를 담는 줄의 높이가 허용 범위를 넘습니다.')
    line.attrib.update((key, str(value)) for key, value in measures.items())


def apply(raw, table_id, band, records, declarations) -> tuple[bytes, dict]:
    """Build new unsigned report bytes without changing any other table or section."""
    parts = draft.parts_from(raw)
    review.body_sections(parts)
    section = review.xml_root(parts[draft.PART])
    if section.tag != '{http://www.hancom.co.kr/hwpml/2011/section}sec':
        raise ValueError('지원하는 HWPX 본문 구역이 아닙니다.')
    header = review.xml_root(parts['Contents/header.xml'])
    styles = {}
    for style in header.iter(draft.HH + 'style'):
        identifier = style.get('id')
        if identifier is None or identifier in styles:
            raise ValueError('양식의 문단 서식 식별자가 없거나 중복되었습니다.')
        styles[identifier] = style
    context = next((item for item in _top_tables(section) if item[0] == table_id), None)
    if context is None:
        raise ValueError('양식의 최상위 문단에서 지정한 직접 표를 찾지 못했습니다.')
    info, grid, runs = _inspect(section, styles, context)
    if info['blocked'] is not None:
        raise ValueError(f'{table_id}: {info["blocked"]}')
    if (not isinstance(band, list) or len(band) != 2 or any(type(i) is not int for i in band)
            or not 0 < band[0] < band[1] <= len(grid.rows)):
        raise ValueError('반복할 빈 데이터 행 범위를 [시작, 끝) 행 번호로 명시하세요.')
    start, end = band
    height = next((h for first, stop, h in runs if first <= start and end <= stop), None)
    if height is None:
        raise ValueError('선택한 범위가 같은 서식의 편집 가능한 빈 데이터 행 안에 있지 않습니다.')
    _record_input(records, grid.cols)
    count = end - start
    change = len(records) - count
    if change and info['fixed_height']:
        raise ValueError('표의 높이가 고정되어 있습니다. 같은 수의 행만 채울 수 있습니다.')
    end_count = len(grid.rows) + change
    row_pitch = height + grid.spacing
    new_height = grid.height + change * row_pitch
    if (end_count > MAX_ROWS or (change and count * row_pitch - grid.spacing > grid.height)
            or not 1 <= new_height <= _MAX_MEASURE):
        raise ValueError('변경한 표의 행 수 또는 높이가 허용 범위를 벗어납니다.')

    _, index, host, _, table, _ = context
    changes = totals.plan(table, info['totals'], band, records, declarations)
    total_anchors = []
    total_receipt = []
    seen = set()
    field_rows = _field_rows(table, grid.rows)
    for r, c, value in changes:
        if (r not in info['totals'] or start <= r < end or not 0 <= c < len(grid.rows[r])
                or (r, c) in seen or not isinstance(value, str) or not review.single_line_xml_text(value)):
            raise ValueError('보호되었거나 확인할 수 없는 합계 셀은 변경할 수 없습니다.')
        seen.add((r, c))
        row = grid.rows[r]
        target = row[c]
        previous = _display(target)
        if previous != value:
            if r == 0 or r in field_rows or _locked(row) or _flag(row, 'header') or not _unlinked(row):
                raise ValueError('보호된 합계 행의 값은 변경할 수 없습니다.')
            total_anchors.append((_writable_cell(target, styles), value))
        total_receipt.append({'row': r, 'cell': c, 'before': previous, 'after': value})

    repeated = grid.rows[start:end]
    if change > 0:
        identifiers = _fresh_ids(section)
        exemplar = repeated[-1]
        insertion = list(table).index(exemplar) + 1
        for offset in range(change):
            clone = _copy_row(exemplar, identifiers)
            table.insert(insertion + offset, clone)
            repeated.append(clone)
    elif change < 0:
        for row in repeated[len(records):]:
            table.remove(row)
        repeated = repeated[:len(records)]
    for r, (row, values) in enumerate(zip(repeated, records), start):
        for cell, value in zip(row, values):
            addr = cell.find(HP + 'cellAddr')
            if int(addr.get('rowAddr')) != r:
                addr.set('rowAddr', str(r))
            if value:
                _set_text(_writable_cell(cell, styles), value)
    for anchor, value in total_anchors:
        _set_text(anchor, value)
    if change:
        for r, addresses in enumerate(grid.addresses[end:], end):
            for address in addresses:
                address.set('rowAddr', str(r + change))
        for zone, top, bottom in grid.zones:
            if top >= end:
                zone.set('startRowAddr', str(top + change))
                zone.set('endRowAddr', str(bottom + change))
        table.set('rowCnt', str(end_count))
        grid.size.set('height', str(new_height))
        _resize_inline_host(host, table, grid, new_height)

    after = _grid(table).matrix[start:start + len(records)]
    if after != records:
        raise ValueError('완성된 표의 셀 값이 검토 대상 레코드와 다릅니다.')

    parts[draft.PART] = draft._xml(section)
    added = [] if _PREVIEW in parts else [_PREVIEW]
    parts[_PREVIEW] = '\r\n'.join(draft.texts(list(section))).encode('utf-8')
    candidate = draft._zip(raw, parts, added)
    draft.validate(raw, candidate, [index, index + 1], 1, added)
    return candidate, {'table': table_id, 'band': band, 'rows': [len(grid.rows), end_count],
                       'height': [grid.height, new_height], 'before': grid.matrix[start:end],
                       'after': after, 'totals': total_receipt}

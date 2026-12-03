"""Read-only validation of literal sums in a selected native report table."""

from fractions import Fraction
import re
import unicodedata
import xml.etree.ElementTree as ET

# Same paragraph namespace as hwp_review; importing its review runtime here would
# load unrelated editor dependencies for what is an XML-only check.
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"

_TOTAL_LABELS = frozenset({
    '계', '합계', '총계', '소계', '소합계', '중간합계', '전체합계', '전체계', '최종합계',
    '총합계', '누계', '총합', '금액합계', '합계금액', '수량합계',
    'total', 'sum', 'subtotal', 'grand total', 'overall total', 'running total',
    'cumulative total', 'total amount', 'total count',
})
_CUMULATIVE_LABELS = frozenset({'누계', 'running total', 'cumulative total'})
_OTHER_SUMMARIES = {'평균', '평균값', '평균치', '비율', '백분율', '최소', '최대', '최솟값', '최댓값',
                    'average', 'mean', 'median', 'minimum', 'maximum', 'percentage'}
_NOTE_LABELS = frozenset({'비고', '참고', '주석', 'note', 'notes', 'remark', 'remarks'})
_FOOTER_LABELS = frozenset({'작성자', '담당자', '확인자', '서명', '작성일', '확인일', 'date', 'signature'})
# Closed, non-rate units. Do not convert scales or infer a unit from a number.
_UNITS = frozenset({
    '건', '개', '대', '명', '회', '곳', '원', '천원', '만원', '억원', '달러',
    'KRW', 'USD', 'EUR', 'JPY', 'kg', 'g', 'mg', 't', '톤', 'm', 'cm', 'mm', 'km',
    'm²', 'm³', '㎡', '㎥', 'L', 'mL', 'kWh', 'Wh', '초', '분', '시간', '일',
})
_UNIT_PATTERN = '|'.join(sorted(map(re.escape, _UNITS)))
_SUFFIX = re.compile(r'(.+?)\s*\(([^()]*)\)')
_HEADER_UNIT = re.compile(rf'(.+?) +({_UNIT_PATTERN})')
_ADDITIVE_KO = (
    '건수', '개수', '수량', '물량', '금액', '총액', '비용', '매출액', '인원', '인원수',
    '횟수', '시간', '질량', '중량', '무게', '부피', '거리', '면적', '용량', '사용량',
)
_ADDITIVE_EN = re.compile(r'\b(?:quantity|qty|count|amount|cost|weight|mass|volume|area|duration|distance|headcount)\b')
_NONADDITIVE_LABELS = frozenset({'구분', '분류', '범주', '항목', 'category', 'classification', 'item', 'number'})
_NONADDITIVE = re.compile(
    r'[%/]|식별|코드|일련|번호|연번|순번|품번|학번|모델|등급|순위|연도|년도|날짜|일자|일시|'
    r'비율|요율|효율|비중|평균|단가|가격|정가|판매가|구매가|단위당|단위금액|최대|최소|온도|농도|밀도|규격|사양|'
    r'\b(?:id|identifier|index|key|code|serial|sku|no\.?|rank|date|year|ratio|rate|pct|price|prices|'
    r'unit[- ](?:cost|amount)|percent(?:age)?|average|mean|min|max|minimum|maximum|per|temperature|'
    r'density|concentration|specification)\b'
)
# Match the report evidence verifier's exact decimal syntax and bounds. Totals
# additionally reject zero-padding (which can denote an identifier) and only
# admit quantities with an independently established column/unit meaning.
_DECIMAL = r'(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+'
_QUANTITY = re.compile(rf'(?P<num>[-+−]?(?:{_DECIMAL})(?:[eE][-+−]?[0-9]+)?)(?: ?(?P<unit>{_UNIT_PATTERN}))?')
_NUMBER_START = re.compile(r'[-+−]?(?:[0-9]|\.[0-9])')
_FORMULA_TYPES = frozenset({'formula', 'calc', 'calculation', 'field_formula', 'field_calc', '%fmu', '%clc'})
_FORMULA_MARKUP = frozenset({
    'formula', 'calc', 'calculation', 'formulaexpr', 'formulaexpression', 'cellformula',
    'calcformula', 'calcexpression', 'formularesult', 'formulafield', 'calcfield', 'formulactrl', 'calcctrl',
})
_FORMULA_CONTROLS = frozenset({'ctrl', 'field', 'fieldbegin', 'fieldend', 'tc'})
_FORMULA_SELECTORS = frozenset({'type', 'fieldtype', 'celltype', 'ctrltype', 'controltype', 'ctrlid', 'id'})
_FORMULA_ERROR = '표의 한글 기본 수식(FORMULA/CALC)을 보존하면서 검산할 수 없습니다. 이 표는 변경하지 마세요.'
_SCOPE_ERROR = '합계 범위를 확정할 수 없습니다. 병합·중간 집계·기존 자료 행이 없는 단순 표에서만 검산할 수 있습니다.'


def _local(name):
    return name.rpartition('}')[2].casefold()


def _native_formula(table):
    nodes = [table]
    while nodes:
        node = nodes.pop()
        if node is not table and node.tag == HP + 'tbl':
            continue
        if not isinstance(node.tag, str):
            continue
        tag = _local(node.tag)
        if tag in _FORMULA_MARKUP:
            return True
        for attr, value in node.attrib.items():
            name, token = _local(attr), value.strip().casefold()
            if name in _FORMULA_MARKUP and token:
                return True
            if name in {'isformula', 'iscalc'} and token in {'1', 'true'}:
                return True
            if tag in _FORMULA_CONTROLS and name in _FORMULA_SELECTORS and token in _FORMULA_TYPES:
                return True
        nodes.extend(reversed(node))
    return False


def _cell_text(cell):
    return '\n'.join(
        ''.join(''.join(text.itertext()) for run in para.findall(HP + 'run') for text in run.findall(HP + 't'))
        for para in cell.findall(f'{HP}subList/{HP}p')
    )


def _plain_text_cell(cell):
    bodies = cell.findall(HP + 'subList')
    if len(bodies) != 1 or len(bodies[0]) != 1 or bodies[0][0].tag != HP + 'p':
        return False
    para = bodies[0][0]
    if para.text and para.text.strip():
        return False
    for child in para:
        if child.tail and child.tail.strip():
            return False
        if child.tag == HP + 'linesegarray':
            continue
        if child.tag != HP + 'run' or (child.text and child.text.strip()):
            return False
        if any(t.tag != HP + 't' or len(t) or (t.tail and t.tail.strip()) for t in child):
            return False
    return True


def _label(text):
    text = ' '.join(unicodedata.normalize('NFKC', text).casefold().split()).rstrip(':').rstrip()
    return text.replace(' ', '') if re.fullmatch(r'[가-힣 ]+', text) else text


def _label_parts(text):
    suffix = _SUFFIX.fullmatch(text.strip().rstrip(':：').rstrip())
    return (_label(suffix[1]), suffix[2]) if suffix else (_label(text), None)


def _total_label(text):
    return _label_parts(text)[0] in _TOTAL_LABELS


def _header_row(cells):
    return bool(cells) and all(cell.get('header') in {'1', 'true'} for cell in cells)


def _rows(table):
    return [row.findall(HP + 'tc') for row in table.findall(HP + 'tr')]


def _marked_totals(rows):
    result = []
    for i, cells in enumerate(rows):
        values = [_cell_text(cell) for cell in cells]
        if not any(_total_label(value) for value in values):
            continue
        if (i == 0 and values[0].strip() and not _total_label(values[0])
                and not any(_NUMBER_START.match(value.strip()) for value in values)):
            continue  # A column heading can say “합계” even without the optional header flags.
        result.append(i)
    return result


def scan(table: ET.Element) -> tuple[list[int], str | None]:
    """Find literal total rows and native calculations in this table only."""
    rows = _rows(table)
    marked = _marked_totals(rows)
    if _native_formula(table):
        return marked, _FORMULA_ERROR
    for cells in rows[1:]:
        first = next((text for cell in cells if (text := _cell_text(cell).strip())), '')
        if _label_parts(first)[0] in _OTHER_SUMMARIES:
            return marked, '평균·비율 등 합계가 아닌 집계값을 검산할 수 없어 이 표는 변경하지 않습니다.'
    return marked, None


def _quantity(text):
    if not isinstance(text, str) or len(text) > 40 or (match := _QUANTITY.fullmatch(text)) is None:
        return None
    token = match['num'].replace('−', '-').lower()
    mantissa, exp, power = token.partition('e')
    integral = mantissa.lstrip('+-').partition('.')[0].replace(',', '')
    if len(token) > 32 or (exp and abs(int(power)) > 64) or (len(integral) > 1 and integral[0] == '0'):
        return None
    return Fraction(token.replace(',', '')), match['unit']


def _heading(text):
    """Require a quantity/amount heading; a unit alone could be a price or rate."""
    text = text.strip()
    normal = unicodedata.normalize('NFKC', text).casefold()
    if normal in _NONADDITIVE_LABELS or _NONADDITIVE.search(normal) or re.search(r'[율률](?=[^가-힣]|$)', normal):
        return False, None, True
    unit = None
    suffix = _SUFFIX.fullmatch(text) or _HEADER_UNIT.fullmatch(text)
    if suffix:
        text, unit = suffix.groups()
        normal = unicodedata.normalize('NFKC', text).casefold().rstrip()
        if normal in _NONADDITIVE_LABELS:
            return False, None, True
    additive = bool(normal.endswith(_ADDITIVE_KO) or _ADDITIVE_EN.search(normal))
    return additive, unit, False


def _flat_row(cells, row, cols):
    if len(cells) != cols:
        return False
    for col, cell in enumerate(cells):
        addr = cell.findall(HP + 'cellAddr')
        span = cell.findall(HP + 'cellSpan')
        if (len(addr) != 1 or len(span) != 1
                or addr[0].get('rowAddr') != str(row) or addr[0].get('colAddr') != str(col)
                or span[0].get('rowSpan') != '1' or span[0].get('colSpan') != '1'):
            return False
    return True


def _note(values, *, footer):
    if not values:
        return False
    label = _label(values[0])
    return ((label in _NOTE_LABELS or (footer and label in _FOOTER_LABELS))
            and not any(_quantity(value.strip()) is not None for value in values[1:]))


def _sum_column(heading, label_unit, original, declared, records, col):
    additive, heading_unit, nonadditive = _heading(heading)
    where = f'합계 행의 {col}번 열(0부터 시작)'
    if declared is None and not additive and not _NUMBER_START.match(original.strip()):
        if not nonadditive and not original.strip() and any(_quantity(record[col]) is not None for record in records):
            raise ValueError(f'{where}: 수치가 있는 열의 집계 여부를 제목에서 확인할 수 없습니다.')
        return None
    if not additive:
        raise ValueError(f'{where}: 식별자·단가·비율이 아닌 수량/금액이 명확한 열만 합산할 수 있습니다.')
    if heading_unit is not None and heading_unit not in _UNITS:
        raise ValueError(f'{where}: 표 제목에 지정된 단위는 검산을 지원하지 않습니다.')
    if declared is None:
        raise ValueError(f'{where}: 최종 자료의 합계 문자열을 선언하세요(null로 생략할 수 없습니다).')
    old = _quantity(original)
    if original.strip() and old is None:
        raise ValueError(f'{where}: 기존 문구 또는 해석할 수 없는 수치는 덮어쓸 수 없습니다.')
    result = _quantity(declared)
    if result is None:
        raise ValueError(f'{where}: 앞뒤 공백이나 0 채움이 없는 정확한 십진수와 같은 단위를 입력하세요.')
    unit = result[1] or heading_unit or label_unit
    unit_error = f'{where}: 원래 단위와 최종 자료 및 선언의 단위를 일치시키세요.'
    if (any(u is not None and u != unit for u in (heading_unit, label_unit, old[1] if old else None))
            or (old is not None and old[1] is not None and result[1] != old[1])):
        raise ValueError(unit_error)
    amount = Fraction()
    for record in records:
        operand = _quantity(record[col])
        if operand is None:
            raise ValueError(f'{where}: 빈 값·식별자·비율을 포함한 자료는 합산할 수 없습니다.')
        if (operand[1] or heading_unit) != unit:
            raise ValueError(unit_error)
        amount += operand[0]
    if amount != result[0]:
        raise ValueError(f'{where}: 선언한 값이 최종 자료의 정확한 합계와 일치하지 않습니다.')
    return declared


def _require_fixed_rows(rows, start, stop, total_rows):
    """A cached aggregate can appear above or below the records, even without a known label."""
    for index, cells in enumerate(rows):
        if start <= index < stop or index in total_rows:
            continue
        values = [_cell_text(cell) for cell in cells]
        if index == 0 and _header_row(cells) and not any(
                _quantity(value.strip().lstrip('₩￦$€¥').strip()) is not None for value in values):
            continue  # Explicit headings can contain digits (for example “2025년 실적”).
        if _note(values, footer=True) and all(_plain_text_cell(cell) for cell in cells):
            continue
        if any(_NUMBER_START.search(value) for value in values):
            raise ValueError(f'원본 {index + 1}행이 고정 메모인지 합계인지 확인할 수 없습니다. '
                             '숫자를 그대로 둔 채 이 표를 변경하지 않습니다.')


def plan(table: ET.Element, total_row_indices: list[int], band, records, declarations) -> list[tuple[int, int, str]]:
    """Return validated edits at original row/physical-column ordinals; never mutate XML."""
    if _native_formula(table):
        raise ValueError(_FORMULA_ERROR)
    rows = _rows(table)
    actual = _marked_totals(rows)
    if total_row_indices != actual:
        raise ValueError('원래 표의 합계 행 주소를 다시 확인하세요.')
    if not isinstance(declarations, list):
        raise ValueError('합계 선언은 row와 cells 항목을 가진 목록이어야 합니다.')
    if (not isinstance(band, (list, tuple)) or len(band) != 2 or any(type(i) is not int for i in band)
            or not 0 < band[0] < band[1] <= len(rows)):
        raise ValueError(_SCOPE_ERROR)
    start, stop = band
    _require_fixed_rows(rows, start, stop, set(actual))
    if not actual and not declarations:
        return []

    supplied = {}
    for entry in declarations:
        if not isinstance(entry, dict) or entry.keys() != {'row', 'cells'}:
            raise ValueError('합계 선언에는 row(원래 행 번호)와 cells(셀 목록)만 입력하세요.')
        row, cells = entry['row'], entry['cells']
        if type(row) is not int or not 0 <= row < len(rows) or row not in actual or row in supplied:
            raise ValueError('합계 선언에는 중복 없이 원래 합계 행의 0부터 시작하는 번호를 입력하세요.')
        if (not isinstance(cells, list) or len(cells) != len(rows[row])
                or any(cell is not None and not isinstance(cell, str) for cell in cells)):
            raise ValueError('합계 행의 원래 물리적 셀마다 합계 문자열 또는 null을 입력하세요.')
        supplied[row] = cells

    if len(actual) != 1:
        raise ValueError(_SCOPE_ERROR)
    total = actual[0]
    if total not in supplied:
        raise ValueError(f'합계 행 {total}의 최종 합계를 선언하세요(원래 0부터 시작하는 행 번호).')
    if stop > total:
        raise ValueError(_SCOPE_ERROR)
    cols = len(rows[total])
    if (table.get('colCnt', str(cols)) != str(cols)
            or not all(_flat_row(row, i, cols) for i, row in enumerate(rows[:total + 1]))
            or any(_cell_text(cell).strip() for row in rows[start:stop] for cell in row)
            or not all(_plain_text_cell(cell) for cell in rows[0])
            or not isinstance(records, (list, tuple)) or not records
            or any(not isinstance(record, (list, tuple)) or len(record) != cols
                   or any(not isinstance(text, str) for text in record) for record in records)):
        raise ValueError(_SCOPE_ERROR)

    headings = [_cell_text(cell) for cell in rows[0]]
    if not _header_row(rows[0]) and any(_NUMBER_START.match(text.strip()) for text in headings):
        raise ValueError(_SCOPE_ERROR)
    for i, row in enumerate(rows[1:total], 1):
        if start <= i < stop:
            continue
        values = [_cell_text(cell) for cell in row]
        if _note(values, footer=False) and all(_plain_text_cell(cell) for cell in row):
            continue
        if any(value.strip() for value in values) or not all(_plain_text_cell(cell) for cell in row):
            raise ValueError(_SCOPE_ERROR)

    original = [_cell_text(cell) for cell in rows[total]]
    labels = [col for col, text in enumerate(original) if _total_label(text)]
    if len(labels) != 1:
        raise ValueError(_SCOPE_ERROR)
    label = labels[0]
    name, label_unit = _label_parts(original[label])
    if name in _CUMULATIVE_LABELS or (label_unit is not None and label_unit not in _UNITS):
        raise ValueError(_SCOPE_ERROR)
    if supplied[total][label] is not None:
        raise ValueError('원래 합계 표시는 바꿀 수 없습니다. 해당 셀에는 null을 입력하세요.')
    edits = []
    for col, (heading, old, declared) in enumerate(zip(headings, original, supplied[total])):
        if col == label:
            continue
        if declared is not None and not _plain_text_cell(rows[total][col]):
            raise ValueError(f'합계 행의 {col}번 열(0부터 시작): 일반 텍스트 셀만 바꿀 수 있습니다.')
        value = _sum_column(heading, label_unit, old, declared, records, col)
        if value is not None:
            edits.append((total, col, value))
    if not edits:
        raise ValueError('합계 행에서 최종 자료와 검산할 수 있는 수량/금액 셀을 하나 이상 선언하세요.')
    return edits

"""Source-only adapter for the current agent: explicit evidence → scoped proposal → independent HWPX draft."""
from contextlib import ExitStack
from fractions import Fraction
import os
import re

from hwp_copy_source import prepare_copy
import hwp_object_captions as caps
import hwp_report_control as control
import hwp_report_figure as figure
import hwp_report_project as project
import hwp_report_table as table_editor
import hwp_review as review
import hwp_template_draft as draft
import hwp_workspace as ws

SCHEMA = 'hwpx-report-proposal-v1'
MAX_LOCATIONS = 10000
MAX_SECTIONS = 32
MAX_TABLES = 8
MAX_DRAFT_CHARS = 60000
MAX_SOURCES = 16
DECIMAL = r"(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+"
NUMBER = re.compile(rf"(?:(?<![0-9A-Za-z])[-+−])?(?:{DECIMAL})(?:[eE][-+−]?[0-9]+)?")
WORD = r"[A-Za-z_][A-Za-z_0-9]*(?:[.-][A-Za-z_0-9]+)*"
TOKENS = re.compile(rf"(?P<name>{WORD}|[0-9]+(?:\.[0-9]+){{2,}})|(?P<number>{NUMBER.pattern})(?P<suffix>{WORD})?")
# Grouping commas are valid inside a quoted field/string, not between distinct values.
CSV_FIELDS = re.compile(r'"(?:[^"]|"")*"|[^,"]+')
JSON_FIELDS = re.compile(r'"(?:[^"\\]|\\.)*"|[^,"]+')


def _closed(obj, fields, label):
    if not isinstance(obj, dict) or set(obj) != set(fields):
        raise ValueError(f'{label}: 필요한 필드 {", ".join(sorted(fields))}')


def _line(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not review.single_line_xml_text(value):
        raise ValueError(f'{label}: 1~{limit}자의 한 줄 본문을 사용하세요.')
    return value


def _path(root, name):
    if not isinstance(name, str) or not name or '\x00' in name:
        raise ValueError('자료는 선택한 작업 폴더 안의 파일이어야 합니다.')
    p = project._unlinked(root / name)
    if not p.is_relative_to(root) or p == root or any(s.startswith(('.', '~')) or ':' in s or s.endswith((' ', '.')) for s in p.relative_to(root).parts):
        raise ValueError('숨김 경로나 작업 폴더 밖의 파일은 보고서 자료로 읽지 않습니다.')
    if ws.is_protected_live_path(p, root) or any(d.name.casefold() == '_review' or os.path.lexists(d / review.APPLY_LOCK) for d in p.parents):
        raise ValueError('보호된 검토 작업 내부의 자료에는 접근하지 않습니다.')
    return p


def _source(root, name):
    p = _path(root, name)
    suffix = p.suffix.lower()
    hangul = suffix in {'.hwp', '.hwpx'}
    if not hangul and suffix not in {'.txt', '.md', '.markdown', '.csv', '.tsv', '.json', '.jsonl', '.log', '.rst', '.yaml', '.yml', '.pdf'}:
        raise ValueError(f'{p.name}: 지원하지 않는 자료 형식입니다. 읽을 수 있는 출처 표시 발췌를 제공하세요.')
    raw = project._capture(p, ws.MAX_HWPX_BYTES if hangul or suffix == '.pdf' else 65536)
    if suffix == '.pdf':
        with review.fitz.open(stream=raw, filetype='pdf') as doc:
            if doc.needs_pass or not 0 < len(doc) <= 120:
                raise ValueError('텍스트 PDF는 암호가 없고 1~120쪽이어야 합니다.')
            rows, size = [], 0
            for i, page in enumerate(doc):
                text = page.get_text().strip()
                if not text:
                    raise ValueError(f'{p.name}: {i+1}쪽에서 텍스트를 추출할 수 없습니다. OCR 결과로 추정하지 않습니다.')
                size += len(text.encode('utf-8'))
                if size > 65536:
                    raise ValueError('PDF 발췌가 64 KiB를 넘습니다. 필요한 쪽을 지정한 발췌를 제공하세요.')
                rows.append({'locator': f'p{i+1}', 'text': text})
    else:
        material = prepare_copy(p, raw, root)[0] if hangul else raw
        extracted, _ = control._material_text(material, '.hwpx' if hangul else suffix)
        text = extracted.decode('utf-8')
        if hangul:
            text = text.removeprefix(control._HWPX_TEXT_NOTE)
        rows = [{'locator': f'L{i}', 'text': s} for i, s in enumerate(text.splitlines(), 1) if s.strip()]
    if not rows or len(rows) > MAX_LOCATIONS:
        raise ValueError('자료가 비어 있거나 줄 수가 한도를 넘습니다.')
    return {'file': p.relative_to(root).as_posix(), 'sha256': review.digest(raw), 'excerpts': rows}


def _inventory(raw):
    parts = draft.parts_from(raw)
    review.body_sections(parts)
    section = review.xml_root(parts[draft.PART])
    if len(section) > MAX_LOCATIONS:
        raise ValueError('양식 문단 수가 한도를 넘습니다.')
    # Reuse the live editor's signature, field-span, lockForm and exact text-anchor admission.
    eligible = set()
    for _, sec, paragraph, runs in ws._body_paragraphs(raw):
        if not runs or not ws._plain_paragraph(paragraph) or any(
            not ws._plain_target(sec, paragraph, anchor, protected) for anchor, _, protected in runs
        ):
            continue
        styles = [node.attrib for node in paragraph.findall(draft.HP + 'run')]
        if styles and all(s == styles[0] for s in styles):
            eligible.add(runs[0][0]['path'][0])
    styles = {s.get('id'): s for s in review.xml_root(parts['Contents/header.xml']).iter(draft.HH + 'style')}
    field_depth = 0  # An empty run has no text anchor: it can still be inside a multi-paragraph field.
    rows = []
    for i, node in enumerate(section):
        runs = node.findall(draft.HP + 'run')
        style = styles.get(node.get('styleIDRef'))
        if (field_depth == 0 and style is not None and style.get('lockForm', '0').lower() in ('0', 'false')
                and len(runs) == 1 and not len(runs[0]) and not (runs[0].text or '').strip()
                and ws._plain_paragraph(node)):
            eligible.add(i)
        for control_node in node.iter():
            if control_node.tag == draft.HP + 'fieldBegin':
                field_depth += 1
            elif control_node.tag == draft.HP + 'fieldEnd':
                field_depth -= 1
        display = '\n'.join(draft.texts([node]))
        tables = sum(1 for _ in node.iter(draft.HP + 'tbl'))
        pictures = sum(1 for _ in node.iter(draft.HP + 'pic'))
        plain = (i in eligible and 0 < i < len(section) - 1 and not project._objects(node)
                 and len(display) <= 8000)
        rows.append({'slot': f'p{i}', 'text': display[:8000], 'text_truncated': len(display) > 8000,
                     'style_id': node.get('styleIDRef'), 'paragraph_style_id': node.get('paraPrIDRef'),
                     'style_name': style.get('name') if style is not None else None,
                     'character_style_ids': list(dict.fromkeys(r.get('charPrIDRef') for r in runs)),
                     'writable': plain, 'tables': tables, 'pictures': pictures})
    return rows, table_editor.inventory(section, styles)


def intake(workspace, template, sources):
    root = ws.work_folder(workspace)
    p = ws._edit_path(root, template, copy_source=True)
    raw = project._capture(p, ws.MAX_HWPX_BYTES)
    working, signed = prepare_copy(p, raw, root)
    if not 1 <= len(sources) <= MAX_SOURCES:
        raise ValueError('보고서에 사용할 자료를 1~16개 명시하세요.')
    docs = []
    total = 0
    for name in sources:
        evidence = _source(root, str(name))
        if root / evidence['file'] == p or any(d['file'] == evidence['file'] for d in docs):
            raise ValueError('자료를 중복 지정하거나 양식을 사실 근거로 사용하지 마세요.')
        total += sum(len(row['text'].encode('utf-8')) for row in evidence['excerpts'])
        if total > 262144:
            raise ValueError('선택한 자료가 총 256 KiB를 넘습니다. 더 작은 발췌를 지정하세요.')
        docs.append(evidence)
    sections, tables = _inventory(working)
    return working, {'template': p.relative_to(root).as_posix(), 'source_sha256': review.digest(raw),
                     'copy': {'source_format': 'hwp5' if p.suffix.lower() == '.hwp' else 'hwpx',
                              'source_signature_detected': signed, 'output_format': 'hwpx', 'output_signed': False},
                     'sections': sections, 'tables': tables, 'sources': docs}


def _tokens(text, left, right):
    for match in TOKENS.finditer(text, left, right):
        if match['number'] or any(c.isdecimal() for c in match[0]):
            yield match


def _token_value(match):
    # Identifiers (A100, x86, H.264, 5G) are evidence only for the exact name, not a measurement.
    return match[0] if match['name'] or match['suffix'] else _number(match[0])


def _cited_numbers(file, source, quote):
    """Only complete tokens inside the quote count. Cutting '000' out of '1,000' cannot establish zero."""
    start = source.index(quote)
    stop = start + len(quote)
    lower = file.lower()
    fields = CSV_FIELDS if lower.endswith('.csv') else JSON_FIELDS if lower.endswith(('.json', '.jsonl')) else None
    spans = (f.span() for f in fields.finditer(source)) if fields else ((0, len(source)),)
    for left, right in spans:
        if left >= stop:
            break
        if right > start:
            for match in _tokens(source, left, right):
                if start <= match.start() and match.end() <= stop:
                    yield _token_value(match)


def _citations(cites, lookup):
    if not isinstance(cites,list) or not 1 <= len(cites) <= 24:
        raise ValueError('각 작성 문단과 그림에는 선택한 자료의 인용 근거가 필요합니다.')
    available = set()
    for item in cites:
        _closed(item, ('file','locator','quote'), '인용 근거')
        key = (_line(item['file'],512,'자료 이름'), _line(item['locator'],32,'근거 위치'))
        quote = _line(item['quote'],1000,'근거 발췌')
        if key not in lookup or quote not in lookup[key]:
            raise ValueError(f'선택한 원문에서 인용을 확인할 수 없습니다: {key[0]} {key[1]}')
        available.update(_cited_numbers(key[0], lookup[key], quote))
    return available


def _number(token):
    if not isinstance(token, str) or len(token) > 32 or not NUMBER.fullmatch(token):
        raise ValueError('계산값은 32자 이하의 십진수 또는 지수 표기 문자열이어야 합니다.')
    literal = token.replace(',', '').replace('−', '-').lower()
    _, exponent, power = literal.partition('e')
    if exponent and abs(int(power)) > 64:
        raise ValueError('검산할 지수의 절댓값이 64를 넘습니다.')
    return Fraction(literal)


def _check_numbers(text, available, calculations):
    """Check local numeric provenance; units, comparability and meaning still require review."""
    if not isinstance(calculations, list) or len(calculations) > 24:
        raise ValueError('한 문단의 계산은 최대 24개입니다.')
    for calc in calculations:
        _closed(calc, ('op', 'values', 'result'), '계산 근거')
        values = calc['values']
        if not isinstance(values, list) or not 2 <= len(values) <= 32:
            raise ValueError('계산에 쓴 피연산자를 명시하세요.')
        operands = [_number(v) for v in values]
        if any(v not in available for v in operands):
            raise ValueError('계산 입력이 이 문단에서 인용한 원자료나 앞 계산에 없습니다.')
        if calc['op'] == 'sum':
            computed = sum(operands)
        elif calc['op'] == 'difference' and len(operands) == 2:
            computed = operands[0] - operands[1]
        elif calc['op'] == 'percent' and len(operands) == 2 and operands[1]:
            computed = 100 * operands[0] / operands[1]
        else:
            raise ValueError('지원하는 계산은 합계·차이·백분율(분모는 0이 아님)입니다.')
        if computed != _number(calc['result']):
            raise ValueError('계산 결과가 근거의 산식과 일치하지 않습니다.')
        available.add(computed)
    missing = [m[0] for m in _tokens(text, 0, len(text)) if _token_value(m) not in available]
    if missing:
        raise ValueError('문단에 인용이나 검산 근거가 없는 수치 또는 식별자가 있습니다: ' + ', '.join(missing))


def _write_tables(raw, jobs, catalog, lookup):
    """Fill original table positions first: changing native rows never inserts a body paragraph."""
    targets = {target['table']: target for target in catalog}
    receipts = []
    characters = 0
    for job in jobs:
        keys = {'table', 'band', 'records'}
        if isinstance(job, dict) and 'totals' in job:
            keys.add('totals')
        _closed(job, keys, '표 작성')
        address = _line(job['table'], 32, '표 위치')
        target = targets.pop(address, None)
        if target is None:
            raise ValueError(f'원본에 없거나 중복 지정된 표입니다: {address}')
        if target['blocked']:
            raise ValueError(f"{address}: {target['blocked']}")
        band = job['band']
        if (not isinstance(band, list) or len(band) != 2 or any(type(n) is not int for n in band)
                or not 0 <= band[0] < band[1] <= target['rows']):
            raise ValueError(f'{address}: 원본의 시작 행과 끝 행(제외)을 지정하세요.')
        records = job['records']
        if not isinstance(records, list) or not 1 <= len(records) <= 200:
            raise ValueError(f'{address}: 표에는 1~200개의 자료 행이 필요합니다.')
        matrix = []
        for record in records:
            keys = {'cells', 'evidence'}
            if isinstance(record, dict) and 'calculations' in record:
                keys.add('calculations')
            _closed(record, keys, '표 자료 행')
            cells = record['cells']
            if not isinstance(cells, list) or len(cells) != target['cols'] or not any(cells):
                raise ValueError(f'{address}: 열 수에 맞는 셀 값과 비어 있지 않은 자료를 지정하세요.')
            for value in cells:
                if value != '':
                    _line(value, 2000, '표 셀')
                characters += len(value)
            if characters > MAX_DRAFT_CHARS:
                raise ValueError('원고 전체가 60,000자를 넘습니다.')
            # Whitespace separates cells; no token can span two cells or borrow another record's citations.
            _check_numbers(' '.join(cells), _citations(record['evidence'], lookup), record.get('calculations', []))
            matrix.append(cells)
        raw, receipt = table_editor.apply(raw, address, band, matrix, job.get('totals', []))
        receipt['evidence'] = [record['evidence'] for record in records]
        if any('calculations' in record for record in records):
            receipt['calculations'] = [record.get('calculations', []) for record in records]
        receipts.append(receipt)
    return raw, receipts, characters


def preview(workspace, template, sources, proposal):
    original, context = intake(workspace, template, sources)
    keys = {'schema', 'template_sha256', 'sources', 'sections'}
    if isinstance(proposal, dict) and 'tables' in proposal:
        keys.add('tables')
    _closed(proposal, keys, '보고서 원고')
    pins = {d['file']: d['sha256'] for d in context['sources']}
    if proposal['schema'] != SCHEMA or proposal['template_sha256'] != context['source_sha256'] or proposal['sources'] != pins:
        raise ValueError('양식 또는 자료가 작성할 때와 다릅니다. 현재 입력을 확인하세요.')
    sections = proposal['sections']
    tables = proposal.get('tables', [])
    if (not isinstance(tables, list) or len(tables) > MAX_TABLES or not isinstance(sections, list)
            or not 1 <= len(sections) + len(tables) <= MAX_SECTIONS):
        raise ValueError(f'작성 영역은 1~{MAX_SECTIONS}개이며 표는 최대 {MAX_TABLES}개입니다.')
    lookup = {(d['file'], e['locator']):e['text'] for d in context['sources'] for e in d['excerpts']}
    candidate, table_receipts, count = _write_tables(original, tables, context['tables'], lookup)
    writable = {s['slot']:i for i,s in enumerate(context['sections']) if s['writable']}
    work = []
    seen = set()
    for sec in sections:
        keys = {'slot','paragraphs'}
        if isinstance(sec,dict) and 'figure' in sec:
            keys.add('figure')
        _closed(sec,keys,'작성 영역')
        slot = _line(sec['slot'],32,'작성 위치')
        if slot not in writable or slot in seen:
            raise ValueError(f'잠겼거나 중복된 작성 위치: {slot}')
        seen.add(slot)
        paragraphs = sec['paragraphs']
        if not isinstance(paragraphs,list) or not 1 <= len(paragraphs) <= 128:
            raise ValueError('각 작성 영역은 1~128개의 문단이어야 합니다.')
        values = []
        for row in paragraphs:
            keys = {'text', 'evidence'}
            if isinstance(row, dict) and 'calculations' in row:
                keys.add('calculations')
            _closed(row, keys, '작성 문단')
            values.append(_line(row['text'], 8000, '작성 문단'))
            available = _citations(row['evidence'], lookup)
            _check_numbers(values[-1], available, row.get('calculations', []))
            count += len(values[-1])
        if count > MAX_DRAFT_CHARS:
            raise ValueError('원고 전체가 60,000자를 넘습니다.')
        diagram = None
        if 'figure' in sec:
            spec = sec['figure']
            figure_fields = {'file', 'sha256', 'caption', 'evidence'}
            if isinstance(spec, dict) and 'calculations' in spec:
                figure_fields.add('calculations')
            _closed(spec, figure_fields, '그림')
            caption = _line(spec['caption'], 240, '그림 설명')
            _check_numbers(caption, _citations(spec['evidence'], lookup), spec.get('calculations', []))
            picpath = _path(ws.work_folder(workspace), spec['file'])
            if picpath.suffix.lower() != '.png':
                raise ValueError('문서에 넣을 그림은 PNG여야 합니다.')
            image = project._capture(picpath,8*1024*1024)
            if review.digest(image) != spec['sha256']:
                raise ValueError('검토한 그림과 현재 PNG가 다릅니다.')
            diagram = (image, caption)
        if not diagram and values == [context['sections'][writable[slot]]['text']]:
            raise ValueError('원문과 동일한 문단은 수정 대상으로 넣지 마세요.')
        work.append((writable[slot], values, diagram, sec))
    changes = []
    # Descending offsets keep all places bound to the original form, even when another slot grows.
    # A figure is compiled after all text jobs so an inserted automatic caption never blocks a later plain job.
    inserted = []
    for idx, values, diagram, sec in sorted(work, key=lambda row:row[0], reverse=True):
        bounds = [idx,idx+1]
        donor = project._donor(candidate, bounds, values, report_slot=True)
        candidate, info = draft.compose(candidate, donor, {'target_range': bounds, 'payload_ranges': [[0, len(values)]]}, report_slot=True)
        change = {'slot': sec['slot'], 'before': info['old_text'], 'after': info['new_text'],
                  'evidence': [row['evidence'] for row in sec['paragraphs']]}
        if any('calculations' in row for row in sec['paragraphs']):
            change['calculations'] = [row.get('calculations', []) for row in sec['paragraphs']]
        changes.append(change)
        inserted.append((idx, len(values) - 1, diagram, sec))
    # The caption compiler deliberately refuses unsupported cross-reference/numbering situations.
    figures_added = 0
    for idx, extra, diagram, sec in sorted(inserted, key=lambda row: row[0]):
        if diagram is None:
            continue
        pos = idx + sum(n for earlier, n, _, _ in inserted if earlier < idx) + extra + figures_added
        bounds = [pos,pos+1]
        values = [sec['paragraphs'][-1]['text']]
        donor = figure.diagram_donor(candidate,bounds,values,*diagram)
        candidate, _ = draft.compose(candidate, donor, {'target_range': bounds, 'payload_ranges': [[0, 2]],
                                     'caption_policy': caps.POLICY}, report_slot=True)
        figures_added += 1
        for c in changes:
            if c['slot']==sec['slot']:
                c['figure'] = dict(sec['figure'])
                break
    return candidate, {'source_sha256':context['source_sha256'], 'sha256':ws.validate_hwpx_bytes(candidate),
                       'copy':context['copy'], 'sources':pins, 'changes':list(reversed(changes)),
                       **({'tables': table_receipts} if table_receipts else {}), 'status':'unapproved_review_draft'}


def save(workspace, template, sources, proposal, output, source_sha, result_sha):
    # A fresh external draft is never an in-place edit, managed approval or submission.
    with ExitStack() as held:
        try:
            root = ws.work_folder(workspace)
            src = ws._edit_path(root, template, copy_source=True)
            dest = ws._edit_path(root, output, new=True)
            candidate, receipt = preview(root, template, sources, proposal)
            if (source_sha, result_sha) != (receipt['source_sha256'], receipt['sha256']):
                raise ValueError('미리 본 원본·결과 해시가 일치하지 않습니다.')
            held.enter_context(ws._edit_reservation(src))
            stage = held.enter_context(ws._staged_bytes(dest.parent, candidate))
            ws._edit_path(root, output, new=True)
            ws._verify_snapshot(stage, result_sha)
            if review.digest(project._capture(ws._edit_path(root, template, copy_source=True), ws.MAX_HWPX_BYTES)) != source_sha:
                raise ValueError('저장 직전 양식이 바뀌었습니다.')
            for name, expected in receipt['sources'].items():
                if review.digest(project._capture(_path(root, name), ws.MAX_HWPX_BYTES)) != expected:
                    raise ValueError('저장 직전 근거 파일이 바뀌었습니다: ' + name)
            for section in proposal['sections']:
                if 'figure' in section:
                    image = section['figure']
                    if review.digest(project._capture(_path(root, image['file']), 8 * 1024 * 1024)) != image['sha256']:
                        raise ValueError('저장 직전 그림이 바뀌었습니다.')
        except (ValueError, OSError) as error:
            raise ws.EditRefused(str(error)) from error
        try:
            ws._publish_fresh(stage, dest)
        except FileExistsError as error:
            raise ws.EditRefused('새 출력 경로에 이미 파일이 있어 저장하지 않았습니다.') from error
    # A later cleanup/read failure is ambiguous, never a pre-publication refusal.
    ws._verify_snapshot(dest, result_sha)
    return {**receipt,'path':str(dest)}

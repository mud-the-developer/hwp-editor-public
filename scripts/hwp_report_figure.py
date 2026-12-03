"""Build a template-derived rich donor with one inline, captioned PNG; compose owns the document write."""
from copy import deepcopy
from itertools import takewhile
from unicodedata import category
from xml.etree import ElementTree as ET

import hwp_object_captions as captions
import hwp_report_harness as harness
import hwp_report_project as projects
import hwp_review as review
import hwp_template_draft as draft


def _child(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


def _caption_pattern(source_body, position, proto):
    """Reuse the preceding simple native caption's typography and number convention, never its old claim."""
    cap_p = projects._continuation(deepcopy(proto))
    previous = next((cap for i in range(position - 1, -1, -1)
                     for cap in reversed(source_body[i].findall('.//' + draft.HP + 'pic/' + draft.HP + 'caption'))), None)
    if previous is None:
        return cap_p, '그림 ', '. ', {'type': 'DIGIT'}, 400
    if previous.get('side') != 'BOTTOM' or len(previous) != 1 or len(previous[0]) != 1:
        raise ValueError('기존 그림 캡션의 배치나 문단 구조를 재사용할 수 없습니다.')
    source_p = previous[0][0]
    runs = source_p.findall(draft.HP + 'run')
    if (source_p.tag != draft.HP + 'p' or len(runs) != 1
            or [n.tag for n in runs[0]] != [draft.HP+'t', draft.HP+'ctrl', draft.HP+'t']):
        raise ValueError('기존 캡션이 복합 서식입니다. 다른 서식으로 바꾸지 않습니다.')
    prefix, control, old_text = list(runs[0])
    if (len(prefix) or len(old_text) or len(control) != 1 or control[0].tag != draft.HP+'autoNum'
            or control[0].get('numType') != 'PICTURE' or len(control[0]) != 1
            or control[0][0].tag != draft.HP+'autoNumFormat' or len(control[0][0])):
        raise ValueError('기존 캡션의 번호와 레이블을 안전하게 재사용할 수 없습니다.')
    for attr in ('styleIDRef', 'paraPrIDRef'):
        cap_p.set(attr, source_p.attrib[attr])
    cap_p[0].set('charPrIDRef', runs[0].attrib['charPrIDRef'])
    lead = prefix.text or ''
    if len(lead) > 40 or not review.single_line_xml_text(lead):
        raise ValueError('그림 번호 앞 문자열을 캡션 레이블로 확인할 수 없습니다.')
    def separates(char):
        return char.isspace() or category(char) in ('Pe', 'Pf', 'Pd') or char in '.:：·>＞'

    separator = ''.join(takewhile(separates, old_text.text or ''))
    gap = int(previous.get('gap', '400'))
    if not 0 <= gap <= 7200:
        raise ValueError('기존 그림 캡션 간격을 안전하게 적용할 수 없습니다.')
    return cap_p, lead, separator, dict(control[0][0].attrib), gap


def _inset(header, paragraph):
    style = next((p for p in header.iter(draft.HH+'paraPr') if p.get('id') == paragraph.get('paraPrIDRef')), None)
    if style is None:
        raise ValueError('그림이 놓일 문단의 서식 폭을 확인할 수 없습니다.')
    widths = []
    for margin in style.iter(draft.HH+'margin'):
        values = {}
        for item in margin:
            key = item.tag.rsplit('}', 1)[-1]
            if key in ('left', 'right', 'intent', 'indent'):
                if item.get('unit') != 'HWPUNIT' or key in values:
                    raise ValueError('그림 문단의 여백 단위를 확인할 수 없습니다.')
                values[key] = int(item.attrib['value'])
        widths.append(max(0, values.get('left', 0)) + max(0, values.get('right', 0))
                      + abs(values.get('intent', values.get('indent', 0))))
    return max(widths, default=0)


def diagram_donor(source, bounds, paragraphs, png, caption):
    """A new body paragraph after the narrative; do not replace an existing image or resize the template."""
    width_px, height_px = harness.png_dimensions(png)
    if not isinstance(caption, str) or not caption.strip() or len(caption) > 240 or not review.single_line_xml_text(caption):
        raise ValueError('그림 설명에는 1~240자의 일반 텍스트를 사용하세요.')
    donor = projects._donor(source, bounds, paragraphs)
    parts = draft.parts_from(donor)
    body = review.xml_root(parts[draft.PART])
    source_body = projects._body(source)
    if (any(n.get('colCount', '1') != '1' for n in source_body.iter(draft.HP + 'colPr'))
            or any(n.get('textDirection', 'HORIZONTAL') != 'HORIZONTAL' for n in source_body.iter(draft.HP + 'secPr'))):
        raise ValueError('다단이나 세로쓰기 양식에는 본문 폭을 추정해 그림을 넣지 않습니다.')
    page = source_body.find('.//' + draft.HP + 'pagePr')
    margin = page.find(draft.HP + 'margin') if page is not None else None
    if page is None or margin is None:
        raise ValueError('양식의 용지와 본문 폭을 확인할 수 없습니다.')
    proto = body[-1]
    cap_p, label, separator, fmt, gap = _caption_pattern(source_body, bounds[0], proto)
    header = review.xml_root(parts['Contents/header.xml'])
    usable = int(page.attrib['width']) - sum(int(margin.get(k, '0')) for k in ('left', 'right', 'gutter'))
    width = min(43200, usable - _inset(header, proto))
    caption_width = width - _inset(header, cap_p)
    if caption_width <= 0:
        raise ValueError('문단 여백을 제외하면 그림 캡션을 놓을 폭이 없습니다.')
    height = round(width * height_px / width_px)
    usable_height = int(page.attrib['height']) - sum(int(margin.get(k, '0')) for k in ('top', 'bottom', 'header', 'footer'))
    if min(width, height) <= 0 or height + 2400 > usable_height:
        raise ValueError('그림과 설명이 용지에 맞지 않습니다. 글꼴이나 페이지를 줄이지 않습니다.')
    paragraph = projects._continuation(deepcopy(proto))
    run = paragraph[0]  # _donor emits one run with one text node per paragraph.
    for child in list(run):
        run.remove(child)
    picture = _child(run, draft.HP + 'pic', id=1, instid=1, zOrder=0, numberingType='PICTURE',
                     textWrap='TOP_AND_BOTTOM', textFlow='BOTH_SIDES', lock=0, dropcapstyle='None',
                     href='', groupLevel=0, reverse=0)
    def hp(tag, **attrs):
        return _child(picture, draft.HP + tag, **attrs)
    hp('offset', x=0, y=0)
    hp('orgSz', width=width, height=height)
    hp('curSz', width=width, height=height)
    hp('flip', horizontal=0, vertical=0)
    hp('rotationInfo', angle=0, centerX=width // 2, centerY=height // 2, rotateimage=1)
    matrices = hp('renderingInfo')
    for tag in ('transMatrix', 'scaMatrix', 'rotMatrix'):
        _child(matrices, draft.HC + tag, e1=1, e2=0, e3=0, e4=0, e5=1, e6=0)
    key = 'report_' + review.digest(png)[:16]
    _child(picture, draft.HC + 'img', binaryItemIDRef=key, bright=0, contrast=0, effect='REAL_PIC', alpha=0)
    rect = hp('imgRect')
    for j, (x, y) in enumerate(((0, 0), (width, 0), (width, height), (0, height))):
        _child(rect, draft.HC + f'pt{j}', x=x, y=y)
    hp('imgClip', left=0, right=width, top=0, bottom=height)
    hp('inMargin', left=0, right=0, top=0, bottom=0)
    hp('imgDim', dimwidth=width, dimheight=height)
    hp('effects')
    hp('sz', width=width, height=height, widthRelTo='ABSOLUTE', heightRelTo='ABSOLUTE', protect=1)
    hp('pos', treatAsChar=1, affectLSpacing=1, flowWithText=1, allowOverlap=0, holdAnchorAndSO=0,
       vertRelTo='PARA', horzRelTo='COLUMN', vertAlign='TOP', horzAlign='LEFT', vertOffset=0, horzOffset=0)
    hp('outMargin', left=0, right=0, top=0, bottom=0)
    cap = hp('caption', side='BOTTOM', fullSz=0, width=width, gap=gap, lastWidth=width)
    sub = _child(cap, draft.HP + 'subList', id='', textDirection='HORIZONTAL', lineWrap='BREAK', vertAlign='TOP',
                 linkListIDRef=0, linkListNextIDRef=0, textWidth=caption_width, textHeight=0, hasTextRef=0, hasNumRef=0)
    crun = cap_p[0]
    crun[0].text = label
    ctrl = _child(crun, draft.HP + 'ctrl')
    counter = _child(ctrl, draft.HP + 'autoNum', numType='PICTURE', num=1)
    _child(counter, draft.HP + 'autoNumFormat', **fmt)
    _child(crun, draft.HP + 't').text = separator + caption
    sub.append(cap_p)
    hp('shapeComment').text = caption
    body.append(paragraph)
    captions.inspect([paragraph])
    hpf = review.xml_root(parts['Contents/content.hpf'])
    manifest = hpf.find(draft.OPF + 'manifest')
    asset = 'BinData/' + key + '.png'
    if manifest is None or asset in parts or any(item.get('id') == key for item in manifest):
        raise ValueError('그림 자원 식별자를 안전하게 추가할 수 없습니다.')
    _child(manifest, draft.OPF + 'item', id=key, href=asset, **{'media-type': 'image/png', 'isEmbeded': '1'})
    parts[asset] = png
    parts[draft.PART] = draft._xml(body)
    parts['Contents/content.hpf'] = draft._xml(hpf)
    return draft._zip(donor, parts, [asset])

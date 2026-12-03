"""Build a template-derived rich donor with one inline, captioned PNG; compose owns the document write."""
from copy import deepcopy
from xml.etree import ElementTree as ET

import hwp_object_captions as captions
import hwp_report_harness as harness
import hwp_report_project as projects
import hwp_review as review
import hwp_template_draft as draft


def _child(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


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
    width = min(43200, int(page.attrib['width']) - sum(int(margin.get(k, '0')) for k in ('left', 'right', 'gutter')))
    height = round(width * height_px / width_px)
    usable_height = int(page.attrib['height']) - sum(int(margin.get(k, '0')) for k in ('top', 'bottom', 'header', 'footer'))
    if min(width, height) <= 0 or height + 2400 > usable_height:
        raise ValueError('그림과 설명이 용지에 맞지 않습니다. 글꼴이나 페이지를 줄이지 않습니다.')
    # Body and caption inherit the selected slot's paragraph/character styles.
    proto = body[-1]
    paragraph = deepcopy(proto)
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
    cap = hp('caption', side='BOTTOM', fullSz=0, width=width, gap=400, lastWidth=width)
    sub = _child(cap, draft.HP + 'subList', id='', textDirection='HORIZONTAL', lineWrap='BREAK', vertAlign='TOP',
                 linkListIDRef=0, linkListNextIDRef=0, textWidth=width, textHeight=0, hasTextRef=0, hasNumRef=0)
    cap_p = deepcopy(proto)
    crun = cap_p[0]
    crun[0].text = '그림 '
    ctrl = _child(crun, draft.HP + 'ctrl')
    counter = _child(ctrl, draft.HP + 'autoNum', numType='PICTURE', num=1)
    _child(counter, draft.HP + 'autoNumFormat', type='DIGIT')
    _child(crun, draft.HP + 't').text = '. ' + caption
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

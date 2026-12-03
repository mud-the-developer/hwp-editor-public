"""Make unsigned working bytes from supported detached HWPX signatures."""

from copy import copy
from io import BytesIO
import posixpath
import re
from urllib.parse import unquote
import xml.etree.ElementTree as ET
from xml.parsers import expat
import zipfile

from hwp_workspace import validate_hwpx_bytes


_SIGNATURE_PATHS = {"meta-inf/signatures.xml", "meta-inf/signature.xml"}
_DS = "{http://www.w3.org/2000/09/xmldsig#}"
_OCF = "{urn:oasis:names:tc:opendocument:xmlns:container}"
_ODF = "{urn:oasis:names:tc:opendocument:xmlns:manifest:1.0}"
_ODF_SIGNATURE = "{urn:oasis:names:tc:opendocument:xmlns:digitalsignature:1.0}"
_ENVELOPES = {_OCF + "signatures", _ODF_SIGNATURE + "document-signatures"}
_XADES = {
    "{http://uri.etsi.org/01903#}",
    "{http://uri.etsi.org/01903/v1.1.1#}",
    "{http://uri.etsi.org/01903/v1.2.2#}",
    "{http://uri.etsi.org/01903/v1.3.2#}",
    "{http://uri.etsi.org/01903/v1.4.1#}",
}
_SIGNATURE_NAMESPACES = {_DS, "{http://www.w3.org/2009/xmldsig11#}", _ODF_SIGNATURE} | _XADES
_SIGNATURE_CHILDREN = {_DS + name for name in ("SignedInfo", "SignatureValue", "KeyInfo", "Object")}
_SIGNATURE_OBJECTS = {ns + "QualifyingProperties" for ns in _XADES}
_SIGNATURE_MEDIA = {"", "application/xml", "text/xml", "application/xmldsig+xml",
                    "application/vnd.oasis.opendocument.digital-signature"}
_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
_ENCRYPTION_NAMESPACES = ("{http://www.w3.org/2001/04/xmlenc#}", "{http://www.w3.org/2009/xmlenc11#}")
_ENCRYPTION_URIS = tuple(ns[1:-1] for ns in _ENCRYPTION_NAMESPACES)
_SIGNATURE_URIS = tuple(ns[1:-1] for ns in _SIGNATURE_NAMESPACES)
_PROTECTION_FLAGS = {"lockform", "formlock", "formlocked", "protectform", "formprotected",
                     "isencrypted", "isdistribution", "isdistributed", "isprotected", "protected",
                     "passwordprotected", "writeprotected", "readonly"}
_PROTECTION_NAMES = {"drm", "drmdata", "password", "passwd", "protection", "documentprotection",
                     "formprotection", "passwordprotection", "writeprotection", "editprotection", "viewtext"}
_REFERENCE_ATTRIBUTES = {"href", "fullpath", "partname", "path", "resource", "about", "target", "src", "uri"}
_SIGNATURE_KEYS = {"signature", "signatures", "digitalsignature", "documentsignatures"}
_XML_DECLARATIONS = re.compile(rb"<!DOCTYPE|<!ENTITY", re.IGNORECASE)
_SIGNATURE_ERROR = "지원하지 않거나 구분이 불명확한 HWPX 서명 메타데이터입니다."
_PROTECTION_ERROR = "암호화·배포·DRM·양식 보호가 설정된 HWPX는 지원하지 않습니다."


def _local(name):
    return name.rpartition("}")[2]


def _key(name):
    return _local(name).casefold().replace("-", "").replace("_", "")


def _protected(name, value=None):
    if name.startswith(_ENCRYPTION_NAMESPACES):
        return True
    key = _key(name)
    if key in _PROTECTION_FLAGS and value is not None:
        return value.strip().casefold() not in ("0", "false")
    return key in _PROTECTION_FLAGS or key in _PROTECTION_NAMES or key.startswith(("encrypt", "distribut"))


def _check_protection(node):
    if _protected(node.tag):
        raise ValueError(_PROTECTION_ERROR)
    for name, value in node.attrib.items():
        # A locked paragraph style is not document encryption. Keep the style
        # intact; the existing body editor excludes paragraphs using it.
        if node.tag == "{http://www.hancom.co.kr/hwpml/2011/head}style" and name == "lockForm":
            continue
        kind = _key(name)
        if (_protected(name, value)
                or _key(node.tag) == "type" and kind == "resource" and value.startswith(_ENCRYPTION_URIS)
                or _key(node.tag) == "meta" and kind in {"name", "property"} and
                _protected(value.rsplit("#", 1)[-1].rsplit(":", 1)[-1], node.get("content", node.text))):
            raise ValueError(_PROTECTION_ERROR)


def _path_marks_signature(value, name):
    path = unquote(value.strip().partition("#")[0].partition("?")[0]).casefold().replace("\\", "/")
    for resolved in (posixpath.normpath("/" + path.lstrip("/")),
                     posixpath.normpath("/" + posixpath.join(posixpath.dirname(name.casefold()), path).lstrip("/"))):
        if (resolved.lstrip("/") in _SIGNATURE_PATHS or resolved.startswith("/_xmlsignatures/")
                or any(resolved.endswith("/" + target) for target in _SIGNATURE_PATHS)):
            return True
    return False


def _mentions_signature(node, name_of_part):
    if (node.tag in _ENVELOPES or any(node.tag.startswith(ns) for ns in _SIGNATURE_NAMESPACES)
            or _key(node.tag) in _SIGNATURE_KEYS):
        return True
    for key, value in node.attrib.items():
        kind = _key(key)
        if (any(key.startswith(ns) for ns in _SIGNATURE_NAMESPACES)
                or kind in _REFERENCE_ATTRIBUTES and (
                    value.startswith(_SIGNATURE_URIS) or _path_marks_signature(value, name_of_part)
                )):
            return True
        if (_key(node.tag) == "meta" and kind in {"name", "property"}
                and _key(value.rsplit("#", 1)[-1].rsplit(":", 1)[-1]) in _SIGNATURE_KEYS):
            return True
        if kind in {"type", "contenttype", "mediatype"} and (
            "digital-signature" in value.casefold() or "xmldsig" in value.casefold()
        ):
            return True
    return False


def _elements(root):
    return (node for node in root.iter() if isinstance(node.tag, str))


def _parse_xml(blob):
    if b"\0" in blob or _XML_DECLARATIONS.search(blob):
        raise ValueError("지원하지 않는 HWPX XML 인코딩 또는 선언입니다.")
    try:
        return ET.fromstring(blob, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True)))
    except (ET.ParseError, LookupError) as error:
        raise ValueError("HWPX XML 메타데이터의 구문이 올바르지 않습니다.") from error


def _detached_signature(root):
    if root.tag == _DS + "Signature":
        signatures = [root]
    elif root.tag in _ENVELOPES and not root.attrib and not (root.text or "").strip():
        signatures = [node for node in root if node.tag is not ET.Comment]
        if not signatures or any(node.tag != _DS + "Signature" for node in signatures) or any(
            (node.tail or "").strip() for node in root
        ):
            raise ValueError(_SIGNATURE_ERROR)
    else:
        raise ValueError(_SIGNATURE_ERROR)

    for signature in signatures:
        if (signature.text or "").strip() or any(
            (child.tag not in _SIGNATURE_CHILDREN and child.tag is not ET.Comment) or (child.tail or "").strip()
            for child in signature
        ):
            raise ValueError(_SIGNATURE_ERROR)
        for node in signature.iter():
            if node.tag is ET.Comment:
                continue
            if not isinstance(node.tag, str) or not any(node.tag.startswith(ns) for ns in _SIGNATURE_NAMESPACES):
                raise ValueError(_SIGNATURE_ERROR)
            if node.tag == _DS + "Object" and (
                (node.text or "").strip() or not len(node) or any(
                    child.tag not in _SIGNATURE_OBJECTS or (child.tail or "").strip() for child in node
                )
            ):
                raise ValueError(_SIGNATURE_ERROR)


def _reference_entries(name, root):
    """Only these package declarations can be deleted without changing document content."""
    if _XML_BASE in root.attrib:
        return (), ""
    if name.casefold() == "meta-inf/manifest.xml" and root.tag == _ODF + "manifest":
        return root.findall(_ODF + "file-entry"), _ODF
    if name.casefold() == "meta-inf/container.xml" and root.tag == _OCF + "container":
        rootfiles = root.findall(_OCF + "rootfiles")
        if len(rootfiles) == 1 and _XML_BASE not in rootfiles[0].attrib:
            entries = rootfiles[0].findall(_OCF + "rootfile")
            if any(node.get("full-path") == "Contents/content.hpf" for node in entries):
                return entries, ""
    return (), ""


def _is_signature_entry(node, namespace, signatures):
    allowed = {namespace + "full-path", namespace + "media-type", "full-path", "media-type"}
    paths = [value for key, value in node.attrib.items() if _key(key) == "fullpath"]
    media = [value for key, value in node.attrib.items() if _key(key) == "mediatype"]
    return (not len(node) and not (node.text or "").strip() and node.attrib.keys() <= allowed
            and len(paths) == 1 and paths[0].removeprefix("/") in signatures
            and len(media) <= 1 and (not media or media[0].casefold() in _SIGNATURE_MEDIA))


def _without_entries(blob, indices):
    """Remove the selected empty elements without serializing other metadata."""
    parser = expat.ParserCreate()
    index = depth = 0
    starts, spans = {}, []

    def start(_tag, _attrs):
        nonlocal index, depth
        if index in indices:
            starts[depth] = parser.CurrentByteIndex
        depth += 1
        index += 1

    def end(_tag):
        nonlocal depth
        depth -= 1
        first = starts.pop(depth, None)
        if first is not None:
            last = parser.CurrentByteIndex
            # Expat reports a closing tag's start, or the offset just after an
            # empty-element tag. The selected elements have no inner markup.
            if blob[last - 2:last] != b"/>":
                if blob[last:last + 2] != b"</":
                    raise ValueError(_SIGNATURE_ERROR)
                last = blob.index(b">", last) + 1
            spans.append((first, last))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(blob, True)
    except expat.ExpatError as error:
        raise ValueError("HWPX 서명 참조 항목을 해석할 수 없습니다.") from error
    if len(spans) != len(indices):
        raise ValueError(_SIGNATURE_ERROR)
    chunks = []
    last = 0
    for first, stop in spans:
        chunks.append(blob[last:first])
        last = stop
    chunks.append(blob[last:])
    return b"".join(chunks)


def _scan_part(name, blob, signatures):
    root = _parse_xml(blob)
    for node in _elements(root):
        _check_protection(node)
    if name in signatures:
        _detached_signature(root)
        return None

    entries, namespace = _reference_entries(name, root)
    references = set()
    for index, node in enumerate(_elements(root)):
        if _mentions_signature(node, name):
            if node not in entries or not _is_signature_entry(node, namespace, signatures):
                raise ValueError(_SIGNATURE_ERROR)
            references.add(index)
    if references:
        return _without_entries(blob, references)
    return None


def unsigned_hwpx(raw: bytes) -> tuple[bytes, bool]:
    """Return unsigned HWPX bytes and whether detached signature metadata was removed.

    Only standard OCF/ODF detached signature XML at two reserved paths is
    removed. No signature is verified and no URI is dereferenced.
    """
    validate_hwpx_bytes(raw, allow_signature_parts=True)
    with zipfile.ZipFile(BytesIO(raw)) as source:
        signatures = {entry.filename for entry in source.infolist() if entry.filename.casefold() in _SIGNATURE_PATHS}
        if signatures and ("mimetype" not in source.namelist() or source.read("mimetype") != b"application/hwp+zip"):
            raise ValueError("서명 메타데이터가 있는 자료의 HWPX 패키지 형식을 확인하세요.")
        rewritten = {}
        for entry in source.infolist():
            name = entry.filename
            if name.casefold() == "meta-inf/rights.xml":
                raise ValueError(_PROTECTION_ERROR)
            if not name.casefold().endswith((".xml", ".hpf", ".rdf", ".rels")):
                continue
            updated = _scan_part(name, source.read(entry), signatures)
            if updated is not None:
                rewritten[name] = updated
        if not signatures:
            # Preflight relaxed only these two filenames; neither exists.
            return raw, False

        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as output:
            output.comment = source.comment
            for entry in source.infolist():
                name = entry.filename
                if name in signatures:
                    continue
                info = copy(entry)
                output.writestr(info, rewritten[name] if name in rewritten else source.read(entry))
                # ZipFile supplies defaults for zero attributes; the source may have none.
                info.external_attr = entry.external_attr
    candidate = buffer.getvalue()
    validate_hwpx_bytes(candidate)
    return candidate, True

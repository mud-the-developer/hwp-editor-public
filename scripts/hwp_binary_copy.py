"""Make a new unsigned HWPX from admitted HWP5 bytes via the bundled engine."""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import zlib

import olefile

from hwp_native_payload import verify_renderer_dependencies

_LIMIT = 64 * 1024 * 1024
_EXPANDED_LIMIT = 2 * _LIMIT
_TIMEOUT = 30
_SOURCE = Path(__file__).resolve().parents[1]
_WORKER = Path(__file__).resolve().with_suffix(".mjs")
_SIGNATURE_FLAGS = (1 << 7) | (1 << 9)
# Bit 0 is compression; bits 1/2/4/8/10 are protection, not signature.
# All other modes (scripts, history, and reserved extensions) are unsupported.
_ALLOWED_FLAGS = 1 | _SIGNATURE_FLAGS
_SIGNATURE_STREAMS = {
    ("docoptions", "digitalsignature"), ("docoptions", "certsignature"),
    ("\x05digitalsignature",),
}
_PUBLIC_KEY = ("docoptions", "publickeyinfo")
_STORAGE = {("docoptions",), ("bodytext",), ("bindata",), ("scripts",)}
_SCRIPTS = {
    ("scripts", "defaultjscript"): bytes(16) + b"\xff" * 4,
    ("scripts", "jscriptversion"): b"\x01" + bytes(7),
}
# Hancom 5.x also writes its standard document bindings with no user code,
# sometimes followed by an empty OnDocument_New callback (HWP5 spec, table 9).
# Recognize only these exact decoded packets. Never interpret stored scripts.
_EMPTY_HANCOM_SCRIPTS = {
    "70a19e3984bf7f0dcda83499a9b1aeec3b2696f9e747cf0b721eb393f8818ae4",
    "e1f35ff38336598f79448c84b41bcb508d53a552808454a76ee12691cb2c97e4",
}
_AUXILIARY = {
    ("fileheader",), ("docinfo",), ("prvimage",), ("prvtext",),
    ("hwpsummaryinformation",), ("\x05hwpsummaryinformation",),
    ("docoptions", "_linkdoc"), ("rhwphwpxorigin",),
}
_SECTION = re.compile(r"section(0|[1-9][0-9]{0,2})", re.ASCII)
_BINARY = re.compile(r"bin[0-9a-f]{4}\.[a-z0-9]{1,12}", re.ASCII)
_BAD_HWP = "HWP5 파일 구조가 올바르지 않습니다."
_PROTECTED = "보호되었거나 지원하지 않는 HWP5 문서는 작업 사본으로 변환할 수 없습니다."
_TOO_LARGE = "HWP5 문서의 크기 또는 복잡도가 허용 범위를 넘었습니다."


def _inflate(data: bytes, limit: int) -> bytes:
    inflater = zlib.decompressobj(-15)
    result = inflater.decompress(data, limit + 1)
    if len(result) > limit:
        raise ValueError(_TOO_LARGE)
    # HWP5 uses raw DEFLATE, sometimes followed by a CRC32 and size trailer.
    tail = inflater.unused_data
    if not inflater.eof or (tail and tail != struct.pack("<II", zlib.crc32(result), len(result))):
        raise ValueError(_BAD_HWP)
    return result


def _records(data: bytes):
    view = memoryview(data)
    offset = 0
    while offset < len(view):
        (header,) = struct.unpack_from("<I", view, offset)
        offset += 4
        size = header >> 20
        if size == 0xfff:
            (size,) = struct.unpack_from("<I", view, offset)
            offset += 4
        end = offset + size
        if end > len(view):
            raise ValueError(_BAD_HWP)
        yield header & 0x3ff, (header >> 10) & 0x3ff, view[offset:end]
        offset = end


def _inspect_body(ole, sections, compressed):
    budget = _EXPANDED_LIMIT
    remaining_records = 300_000
    for name, first_tag, minimum in [("DocInfo", 16, 26)] + [
        (sections[index], 66, 22) for index in range(len(sections))
    ]:
        data = ole.openstream(name).read()
        if compressed:
            data = _inflate(data, min(_LIMIT, budget))
        budget -= len(data)
        if budget < 0:
            raise ValueError(_TOO_LARGE)
        records = _records(data)
        tag, level, first = next(records, (None, None, b""))
        if tag != first_tag or level != 0 or len(first) < minimum:
            raise ValueError(_BAD_HWP)
        if first_tag == 16 and struct.unpack_from("<H", first)[0] != len(sections):
            raise ValueError(_BAD_HWP)
        for tag, level, payload in records:
            remaining_records -= 1
            if remaining_records < 0 or level > 64:
                raise ValueError(_TOO_LARGE)
            if first_tag == 16 and tag == 18:
                # Linked BinData refers to a different file, not an embedded resource.
                if not payload or (payload[0] & 0xf) not in (1, 2):
                    raise ValueError(_PROTECTED)
            if first_tag == 66 and (tag == 91 or (tag == 71 and payload[3:4] == b"%")):
                # FORM_OBJECT and field controls can carry forms/locking semantics.
                raise ValueError(_PROTECTED)


def _inspect_hwp5(raw: bytes) -> bool:
    if not isinstance(raw, bytes) or len(raw) < 512 or not raw.startswith(olefile.MAGIC):
        raise ValueError(_BAD_HWP)
    if len(raw) > _LIMIT:
        raise ValueError(_TOO_LARGE)
    try:
        with olefile.OleFileIO(io.BytesIO(raw), raise_defects=olefile.DEFECT_INCORRECT) as ole:
            if ole.get_type("FileHeader") != olefile.STGTY_STREAM or ole.get_size("FileHeader") != 256:
                raise ValueError(_BAD_HWP)
            header = ole.openstream("FileHeader").read()
            if len(header) != 256 or header[:32] != b"HWP Document File".ljust(32, b"\0") or header[35] != 5:
                raise ValueError(_BAD_HWP)
            flags, license_flags, encryption_version = struct.unpack_from("<III", header, 36)
            # The plain Hancom blank2010 template declares algorithm version 4.
            # The password bit, not this version, marks encryption; require actual
            # readable DocInfo/body records below and never invoke a decryptor.
            if flags & ~_ALLOWED_FLAGS or license_flags or encryption_version > 4:
                raise ValueError(_PROTECTED)
            signed = bool(flags & _SIGNATURE_FLAGS)

            entries = ole.listdir(streams=True, storages=True)
            if len(entries) > 1024:
                raise ValueError(_TOO_LARGE)
            seen = set()
            sections = {}
            declared_size = 0
            for parts in entries:
                if not all(part.isascii() for part in parts):
                    raise ValueError(_PROTECTED)
                path = tuple(part.casefold() for part in parts)
                if path in seen:
                    raise ValueError(_BAD_HWP)
                seen.add(path)
                if ole.get_type(parts) == olefile.STGTY_STORAGE:
                    if path not in _STORAGE:
                        raise ValueError(_PROTECTED)
                    continue
                size = ole.get_size(parts)
                declared_size += size
                if declared_size > len(raw):
                    raise ValueError(_BAD_HWP)
                if path in _SIGNATURE_STREAMS:
                    if not size:
                        raise ValueError(_BAD_HWP)
                    signed = True
                elif path in _SCRIPTS:
                    if size > 512:
                        raise ValueError(_PROTECTED)
                    script = ole.openstream(parts).read()
                    if flags & 1:
                        script = _inflate(script, 512)
                    if script != _SCRIPTS[path] and not (
                        path == ("scripts", "defaultjscript")
                        and hashlib.sha256(script).hexdigest() in _EMPTY_HANCOM_SCRIPTS
                    ):
                        raise ValueError(_PROTECTED)
                elif path in _AUXILIARY or path == _PUBLIC_KEY:
                    continue
                elif len(path) == 2 and path[0] == "bodytext" and (match := _SECTION.fullmatch(path[1])):
                    sections[int(match[1])] = parts
                elif len(path) != 2 or path[0] != "bindata" or not _BINARY.fullmatch(path[1]):
                    raise ValueError(_PROTECTED)

            if _PUBLIC_KEY in seen and not signed:
                raise ValueError(_PROTECTED)
            if not sections or set(sections) != set(range(len(sections))) or ("docinfo",) not in seen:
                raise ValueError(_BAD_HWP)
            _inspect_body(ole, sections, bool(flags & 1))
            return signed
    except (OSError, IndexError, OverflowError, RecursionError, struct.error, zlib.error):
        raise ValueError(_BAD_HWP) from None


def _node_executable(workspace=None) -> Path:
    name = "node.exe" if os.name == "nt" else "node"
    excluded = (Path.cwd() if workspace is None else workspace).resolve()
    identity = excluded.stat()
    for raw in os.environ.get("PATH", "").split(os.pathsep):
        directory = Path(raw.strip('"') if os.name == "nt" else raw)
        # Never let an empty or relative PATH entry select a workspace executable.
        if directory.is_absolute():
            candidate = directory / name
            if candidate.is_relative_to(excluded):
                continue
            if candidate.is_file() and os.access(candidate, os.X_OK):
                try:
                    resolved = candidate.resolve(strict=True)
                    # Lexical comparisons miss aliases on case/normalization-insensitive
                    # volumes. Check both the PATH spelling and the executable's target.
                    parents = set(candidate.parents) | set(resolved.parents)
                    if not any(os.path.samestat(identity, parent.stat()) for parent in parents):
                        return resolved
                except (OSError, RuntimeError):
                    continue
    raise ValueError("HWP5 작업 사본 변환에 필요한 Node.js 실행 파일을 PATH에서 찾을 수 없습니다.")


def _export_hwpx(raw: bytes, workspace) -> bytes:
    if getattr(sys, "frozen", False):
        raise ValueError("HWP5 작업 사본 변환에는 HWP Editor 소스 실행 환경이 필요합니다.")
    try:
        verify_renderer_dependencies(_SOURCE)
        if not stat.S_ISREG(_WORKER.lstat().st_mode):
            raise ValueError()
    except (OSError, ValueError, RecursionError):
        raise ValueError("설치된 HWP5 변환기 또는 고정된 엔진 파일을 확인할 수 없습니다.") from None

    # No document path, process settings, preload hooks, credentials or shell.
    environment = {"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")} if os.name == "nt" else {}
    try:
        node = _node_executable(workspace)
        result = subprocess.run(
            [str(node), "--max-old-space-size=192", "--wasm-max-mem-pages=8192",
             "--wasm-num-compilation-tasks=2", str(_WORKER)],
            input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=_WORKER.parent, env=environment, timeout=_TIMEOUT, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("HWP5 작업 사본 변환 시간이 허용 범위를 넘었습니다.") from None
    except OSError:
        raise ValueError("로컬 HWP5 변환기를 실행할 수 없습니다.") from None
    if result.returncode == 2:
        raise ValueError("HWP5 내용을 손실 없이 변환할 수 없어 작업 사본을 만들지 않았습니다.")
    if result.returncode or len(result.stdout) > _LIMIT or not result.stdout.startswith(b"PK\x03\x04"):
        raise ValueError("지원되는 HWPX 작업 사본을 만들 수 없습니다.")
    return result.stdout


def convert_hwp5(raw: bytes, *, workspace=None) -> tuple[bytes, bool]:
    """Return new HWPX bytes and whether HWP5 signature markers were present.

    This is structural detection, not signature verification. The caller must
    validate the exported HWPX and is responsible for publishing the new file.
    """
    signed = _inspect_hwp5(raw)
    return _export_hwpx(raw, workspace), signed

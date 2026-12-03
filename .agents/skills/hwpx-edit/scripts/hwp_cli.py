"""Local, non-interactive HWPX document tool for an existing agent."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys


class UsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def sha256(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("SHA-256은 소문자 16진수 64자리여야 합니다.")
    return value


def arguments(argv):
    parser = Parser(description="양식과 근거로 HWPX 보고서를 작성하거나 문구를 교정합니다. 도우미는 모델을 호출하지 않습니다.", allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True, metavar="DIR", help="작업 폴더 (상대 또는 절대 경로)")
    parser.add_argument("--editor-root", type=Path, metavar="DIR",
                        help="신뢰한 HWP Editor 소스의 절대 경로 (기본: 편집기 .venv의 상위 폴더)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in (("report-inspect", "양식의 본문·표와 채울 수 있는 반복 행, 선택 자료 읽기"),
                              ("report-preview", "출처별 본문·그림·표 행을 반영한 실제 후보 미리보기"),
                              ("report-save", "검토한 보고서를 별도 HWPX 초안으로 저장")):
        cmd = commands.add_parser(name, help=description, description=description, allow_abbrev=False)
        cmd.add_argument("file", type=Path, metavar="FORM", help="읽기만 할 원본 .hwp(HWP5) 또는 .hwpx")
        cmd.add_argument("--source", action="append", required=True, metavar="FILE", help="선택한 근거 자료. 여러 파일은 반복 지정")
        if name == "report-save":
            cmd.add_argument("--output", type=Path, required=True, metavar="NEW.hwpx")
            cmd.add_argument("--expect-sha256", type=sha256, required=True)
            cmd.add_argument("--expect-result-sha256", type=sha256, required=True)
    for name, help_text in (("inspect", "일반 본문과 현재 파일 해시 조회"), ("preview", "검증된 변경 전후 조회 (저장 안 함)"),
                            ("edit", "확인한 변경을 별도 HWPX 사본에 저장")):
        command = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        command.add_argument("file", type=Path, help="작업 폴더 안의 원본 .hwp(HWP5) 또는 .hwpx")
        command.add_argument("--expect-sha256", type=sha256, required=name == "edit", metavar="SHA256", help="확인한 원본의 source_sha256")
        if name == "inspect":
            command.add_argument("--offset", type=int, default=0, help="첫 구간의 위치 (기본: 0)")
            command.add_argument("--limit", type=int, default=20, help="최대 구간 수 (1~100, 기본: 20)")
        else:
            text = command.add_mutually_exclusive_group(required=True)
            text.add_argument("--find", help="고유한 한 줄 문구. 빈 내부 본문은 --find= 사용")
            text.add_argument("--stdin", action="store_true", help='UTF-8 JSON {"find":"…","replace":"…"}를 표준 입력으로 받기')
            command.add_argument("--replace", help="바꿀 문구 (--find와 같이 사용)")
            if name == "edit":
                command.add_argument("--expect-result-sha256", type=sha256, required=True, metavar="SHA256",
                                     help="preview에서 확인한 결과의 sha256")
                command.add_argument("--output", type=Path, required=True, metavar="NEW.hwpx",
                                     help="원본·기존 파일을 덮어쓰지 않고 저장할 새 .hwpx")
    args = parser.parse_args(argv)
    if args.command in ("preview", "edit") and (args.find is None) != (args.replace is None):
        raise UsageError("--find와 --replace를 함께 지정하거나 --stdin만 사용하세요.")
    return args


def stdin_object():
    if sys.stdin.isatty():
        raise UsageError("--stdin에는 UTF-8 JSON을 파이프로 전달하세요.")
    from hwp_review import parse_json

    maximum = 512 * 1024
    raw = sys.stdin.buffer.read(maximum + 1)
    if len(raw) > maximum:
        raise UsageError("표준 입력 JSON은 512 KiB 이하여야 합니다.")
    try:
        data = parse_json(raw.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise UsageError("올바른 UTF-8 JSON 객체 하나를 전달하세요.") from error
    return data


def phrases(args):
    if not args.stdin:
        return args.find, args.replace
    data = stdin_object()
    if not isinstance(data, dict) or data.keys() != {"find", "replace"} or not all(isinstance(v, str) for v in data.values()):
        raise UsageError("표준 입력 JSON에는 문자열 find와 replace만 필요합니다.")
    return data["find"], data["replace"]


def bind_editor(root):
    # A copied/symlinked skill can run anywhere. Never look in the document cwd
    # or the copied skill's ancestors for Python modules.
    if root is None:
        venv = Path(sys.prefix)
        if sys.prefix == sys.base_prefix or venv.name != ".venv":
            raise UsageError("편집기 .venv의 Python을 사용하거나 --editor-root로 소스 절대 경로를 지정하세요.")
        root = venv.parent
    if (not root.is_absolute() or not (root / "scripts/hwp_workspace.py").is_file()
            or not (root / ".agents/skills/hwpx-edit/SKILL.md").is_file()):
        raise UsageError("--editor-root에는 hwpx-edit 스킬이 포함된 HWP Editor 체크아웃의 절대 경로가 필요합니다.")
    sys.path.insert(0, str(root / "scripts"))


def main(argv=None):
    try:
        args = arguments(argv)
        bind_editor(args.editor_root)
        from hwp_copy_source import prepare_copy
        from hwp_workspace import EditRefused, edit_live_phrase, inspect_live_text, preview_live_phrase

        root = args.workspace.absolute()  # Preserve lexical paths for the shared link/protected-path checks.
        if args.command.startswith("report-"):
            import hwp_report_skill as report
            if args.command == "report-inspect":
                _, result = report.intake(root, args.file, args.source)
            elif args.command == "report-preview":
                _, result = report.preview(root, args.file, args.source, stdin_object())
            else:
                try:
                    result = report.save(root, args.file, args.source, stdin_object(), args.output,
                                         args.expect_sha256, args.expect_result_sha256)
                except EditRefused as error:
                    return refused(error)
        elif args.command == "inspect":
            result = inspect_live_text(root, args.file, offset=args.offset, limit=args.limit,
                                       expected_sha256=args.expect_sha256, prepare_copy=prepare_copy)
        else:
            find, replace = phrases(args)
            if args.command == "preview":
                result = preview_live_phrase(root, args.file, find, replace,
                                             expected_sha256=args.expect_sha256, prepare_copy=prepare_copy)
            else:
                try:
                    result = edit_live_phrase(root, args.file, find, replace, output=args.output,
                                              expected_sha256=args.expect_sha256, expected_result_sha256=args.expect_result_sha256,
                                              prepare_copy=prepare_copy)
                except EditRefused as error:
                    return refused(error)
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2 if isinstance(error, UsageError) else 1
    print(json.dumps({"ok": True, "command": args.command, "written": args.command in ("edit", "report-save"), **result}, ensure_ascii=False))
    return 0


def refused(error):
    print(json.dumps({"ok": False, "written": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
    return 3


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())

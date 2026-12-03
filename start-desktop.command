#!/bin/sh
# macOS Finder or a Linux shell; keep the source checkout separate from the document workspace.
root=$(CDPATH= cd -P "$(dirname "$0")" && pwd -P) || exit 1
if [ ! -x "$root/.venv/bin/python" ]; then
    printf '%s\n' 'Python 환경이 없습니다. docs/desktop-app.md의 공통 GUI 설치 명령을 먼저 실행하세요.' >&2
    exit 1
fi
exec "$root/.venv/bin/python" -I -B -X utf8 "$root/scripts/hwp_gui.py" "$@"

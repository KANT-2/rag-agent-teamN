"""Team Agent API 키(Bearer) 발급·재발급·확인·끄기.

이 키는 OpenAI 키와 다르다. 튜터님(Portal Runner)이 우리 서버 /agent/invoke 를 부를 때 쓰는 출입증이다.
키 원문은 발급할 때 이 화면에 한 번만 나온다. 서버에는 해시만 저장된다.

    python scripts/agent_key.py status          # 지금 켜져 있는지
    python scripts/agent_key.py issue           # 처음 발급 (이미 있으면 거절)
    python scripts/agent_key.py rotate          # 재발급: 새 키로 바꾸고 옛 키는 바로 막음
    python scripts/agent_key.py off             # 끄기: 키 파일 삭제 → "인증 없음"

서버를 다시 켤 필요는 없다 (서버가 요청마다 키 파일을 다시 읽는다).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag_agent import auth  # noqa: E402

PORTAL_STEPS = """\
다음 순서로 Portal 에 등록하세요 (키는 Portal [Agent 설정] 에만 넣습니다. Git·Slack·Q&A·채팅 금지):
  1. Portal → Agent 설정 → 인증 방식: Bearer 선택
  2. API Key 칸에 위 키를 붙여 넣고 저장 (저장 후에는 Portal 에서도 다시 볼 수 없음)
  3. [연결 확인] → [사전 테스트] 다시 실행 → 모두 PASS 인지 확인
"""


def _confirm(message: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    print(message)
    try:
        return input("계속하려면 y 를 입력하세요: ").strip().lower() == "y"
    except EOFError:
        print("입력을 받을 수 없어 멈춥니다. 확인했다면 --yes 를 붙여 다시 실행하세요.")
        return False


def _show_key(key: str, record: dict) -> None:
    print()
    print("=" * 64)
    print(f"  새 API 키: {key}")
    print("=" * 64)
    print(f"  구별 표시(fingerprint): {record['fingerprint']}   발급 시각: {record['created_at']}")
    print("  이 키는 다시 볼 수 없습니다. 지금 Portal 에 붙여 넣으세요.")
    print()
    print(PORTAL_STEPS)


def cmd_status(_args) -> int:
    state, record = auth.load_state()
    print(f"키 파일: {auth.KEY_FILE}")
    if state == "off":
        print('상태: 꺼짐 - 키 검사 안 함 (Portal "인증 없음" 과 맞아야 함)')
    elif state == "on":
        print("상태: 켜짐 - /agent/invoke 는 Bearer 키가 맞아야 응답 (Portal \"Bearer\" 와 맞아야 함)")
        print(f"구별 표시(fingerprint): {record.get('fingerprint')}   발급 시각: {record.get('created_at')}")
    else:
        print("상태: 오류 - 키 파일을 읽을 수 없어 모든 /agent/invoke 호출이 막힘. rotate 로 새로 발급하거나 off 로 끄세요.")
        return 1
    return 0


def cmd_issue(args) -> int:
    state, _ = auth.load_state()
    if state != "off":
        print("이미 키가 있습니다. 바꾸려면 rotate 를 쓰세요. (지금 상태: python scripts/agent_key.py status)")
        return 1
    if not _confirm(
        "키를 켜면 Portal 을 Bearer 로 바꾸고 이 키를 등록하기 전까지 Portal 호출이 401 로 막힙니다.",
        args.yes,
    ):
        return 1
    key, record = auth.issue()
    _show_key(key, record)
    return 0


def cmd_rotate(args) -> int:
    if not _confirm(
        "재발급하면 옛 키는 바로 막힙니다. 공식 평가가 진행 중이면 하지 마세요 (제출 시점의 키로 평가·재시도함).\n"
        "새 키를 Portal 에 다시 등록하고 사전 테스트를 다시 돌려야 합니다.",
        args.yes,
    ):
        return 1
    key, record = auth.issue()
    _show_key(key, record)
    return 0


def cmd_off(args) -> int:
    if not _confirm(
        "키를 끄면 누구나 /agent/invoke 를 부를 수 있습니다. Portal 인증 방식도 \"인증 없음\" 으로 바꾸고 사전 테스트를 다시 돌리세요.",
        args.yes,
    ):
        return 1
    removed = auth.remove()
    print("키 파일을 지웠습니다. 이제 키 검사를 하지 않습니다." if removed else "이미 꺼져 있습니다.")
    return 0


def main() -> int:
    # 윈도우 터미널(cp949)에서 못 찍는 글자가 있어도 멈추지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Team Agent API 키(Bearer) 발급·재발급·확인·끄기")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func, help_text in (
        ("status", cmd_status, "지금 상태 보기"),
        ("issue", cmd_issue, "처음 발급"),
        ("rotate", cmd_rotate, "재발급 (옛 키 즉시 무효)"),
        ("off", cmd_off, "끄기 (인증 없음)"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--yes", action="store_true", help="확인 질문 없이 진행")
        p.set_defaults(func=func)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

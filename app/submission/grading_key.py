"""채점 전용 키를 Runner 프로세스의 환경에서만 관리한다."""
from __future__ import annotations

import os

from app.errors import Conflict
from app.storage import db

KEY_ENV = "RAG_GRADING_OPENAI_API_KEY"


def grading_openai_key() -> str | None:
    return os.getenv(KEY_ENV) or None


def valid_key(value: object) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 512 and value.isascii()
            and value.isprintable() and not any(character.isspace() for character in value))


def grading_key_status() -> bool:
    return bool(grading_openai_key())


def set_grading_key(key: str) -> bool:
    from app.submission.selection import active_submission

    if not valid_key(key):
        raise ValueError("채점용 OpenAI API 키를 확인하세요.")
    with db.transaction():
        if active_submission() is not None:
            raise Conflict("평가가 진행 중인 동안 채점용 키를 변경할 수 없습니다.")
        os.environ[KEY_ENV] = key
    return True

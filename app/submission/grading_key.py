"""서버 전용 저장소에서 Runner의 채점용 키를 관리한다."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.config import get_settings
from app.errors import Conflict
from app.storage import credentials, db

KEY_ENV = "RAG_GRADING_OPENAI_API_KEY"


def _key_path() -> Path:
    db_path = get_settings().db_path
    return db_path.with_name(f".{db_path.name}.grading-openai-key")


def grading_openai_key() -> str | None:
    try:
        try:
            sealed = _key_path().read_text(encoding="ascii")
        except FileNotFoundError:
            return os.getenv(KEY_ENV) or None
        key = credentials.unseal(sealed)
        if not valid_key(key):
            raise ValueError
        return key
    except (OSError, RuntimeError, ValueError):
        raise RuntimeError("저장된 채점용 OpenAI API 키를 읽을 수 없습니다.") from None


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
        path = _key_path()
        temporary = None
        try:
            sealed = credentials.seal(key)
            with NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent,
                                    prefix=f"{path.name}-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(path)
        except (OSError, RuntimeError, ValueError):
            raise RuntimeError("채점용 OpenAI API 키를 저장할 수 없습니다.") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return True

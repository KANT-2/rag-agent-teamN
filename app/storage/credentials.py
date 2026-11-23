"""서버에서 사용할 개인 API 키를 암호화한다.

암호 키는 SQLite 파일 옆 .work-job-key 에 한 번 만들어 둔다 (같은 DB 를 쓰는 프로세스가 함께 쓴다).
실행이 끝나거나 취소되면 작업 행의 credential 을 지운다.
"""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypeGuard

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.storage import db


def valid_api_key(value: object) -> TypeGuard[str]:
    return (isinstance(value, str) and 0 < len(value) <= 512 and value.isascii()
            and value.isprintable() and not any(character.isspace() for character in value))


def _cipher() -> Fernet:
    path = get_settings().db_path.parent / ".work-job-key"
    with db.operation_lock("credentials", "work-job-key", timeout=5) as acquired:
        if not acquired:
            raise RuntimeError("작업 인증 정보를 준비하지 못했습니다. 다시 시도하세요.")
        if not path.exists():
            temporary = None
            try:
                with NamedTemporaryFile(dir=path.parent, prefix=".work-job-key-", delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(Fernet.generate_key())
                    stream.flush()
                    os.fsync(stream.fileno())
                # 파일을 닫은 뒤에 이름을 바꾼다. Windows 는 열려 있는 파일의 이름을 바꾸지 못한다.
                temporary.replace(path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)  # 이름을 바꾸지 못했을 때 남은 임시 파일을 지운다
        return Fernet(path.read_bytes())


def seal(key: str | None) -> str | None:
    return _cipher().encrypt(key.encode()).decode() if key else None


def unseal(token: str | None) -> str | None:
    try:
        return _cipher().decrypt(token.encode()).decode() if token else None
    except InvalidToken as exc:
        raise RuntimeError("작업의 개인 API 키를 읽을 수 없습니다. 키를 입력하고 다시 실행하세요.") from exc

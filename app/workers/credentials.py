"""Encrypt personal API credentials while a queued step needs them."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.storage import db


def _cipher() -> Fernet:
    path = get_settings().db_path.parent / ".work-job-key"
    with db.operation_lock("rag_work_jobs", "credential-key", timeout=5) as acquired:
        if not acquired:
            raise RuntimeError("작업 인증 정보를 준비하지 못했습니다. 다시 시도하세요.")
        if not path.exists():
            with NamedTemporaryFile(dir=path.parent, prefix=".work-job-key-", delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(Fernet.generate_key())
                    stream.flush()
                    os.fsync(stream.fileno())
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
        return Fernet(path.read_bytes())


def seal(key: str | None) -> str | None:
    return _cipher().encrypt(key.encode()).decode() if key else None


def unseal(token: str | None) -> str | None:
    try:
        return _cipher().decrypt(token.encode()).decode() if token else None
    except InvalidToken as exc:
        raise RuntimeError("작업의 개인 API 키를 읽을 수 없습니다. 키를 입력하고 다시 실행하세요.") from exc

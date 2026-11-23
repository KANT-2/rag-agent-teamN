"""Google 계정별 작업용 OpenAI 키 저장소."""
from __future__ import annotations

from app.storage import credentials, db


def configured(subject: str) -> bool:
    row = db.get_conn().execute("SELECT 1 FROM personal_openai_keys WHERE subject=?", (subject,)).fetchone()
    return row is not None


def store(subject: str, key: str) -> None:
    encrypted = credentials.seal(f"{subject}\0{key}")
    db.get_conn().execute(
        "INSERT INTO personal_openai_keys(subject, credential) VALUES (?, ?) "
        "ON CONFLICT(subject) DO UPDATE SET credential=excluded.credential",
        (subject, encrypted),
    )


def read(subject: str) -> str | None:
    row = db.get_conn().execute("SELECT credential FROM personal_openai_keys WHERE subject=?", (subject,)).fetchone()
    if row is None:
        return None
    try:
        owner, _, key = (credentials.unseal(row["credential"]) or "").partition("\0")
        if owner != subject or not credentials.valid_api_key(key):
            raise ValueError
        return key
    except (OSError, RuntimeError, ValueError):
        raise RuntimeError("저장된 작업용 OpenAI 키를 읽을 수 없습니다. 접속 설정에서 다시 저장해 주세요.") from None


def delete(subject: str) -> None:
    db.get_conn().execute("DELETE FROM personal_openai_keys WHERE subject=?", (subject,))

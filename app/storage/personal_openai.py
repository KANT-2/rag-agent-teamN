"""Google 계정별 작업용 OpenAI 키 저장소."""
from sqlalchemy import delete as remove, select
from sqlalchemy.dialects.sqlite import insert
from app.storage import credentials, db
from app.storage.models import PersonalOpenAIKey


def configured(subject: str) -> bool:
    return db.scalar(select(PersonalOpenAIKey.subject).where(PersonalOpenAIKey.subject == subject)) is not None


def store(subject: str, key: str) -> None:
    statement = insert(PersonalOpenAIKey).values(subject=subject, credential=credentials.seal(f"{subject}\0{key}"))
    db.execute(statement.on_conflict_do_update(index_elements=[PersonalOpenAIKey.subject],
                                              set_={"credential": statement.excluded.credential}))


def read(subject: str) -> str | None:
    encrypted = db.scalar(select(PersonalOpenAIKey.credential).where(PersonalOpenAIKey.subject == subject))
    if encrypted is None:
        return None
    try:
        owner, _, key = (credentials.unseal(encrypted) or "").partition("\0")
        if owner != subject or not credentials.valid_api_key(key):
            raise ValueError
        return key
    except (OSError, RuntimeError, ValueError):
        raise ValueError("저장된 작업용 OpenAI 키를 읽을 수 없습니다. 접속 설정에서 다시 저장해 주세요.") from None


def delete(subject: str) -> None:
    db.execute(remove(PersonalOpenAIKey).where(PersonalOpenAIKey.subject == subject))

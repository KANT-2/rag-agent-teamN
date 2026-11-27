"""Google subject에 묶어 암호화한 본인 실험용 OpenAI 키. 평문은 실행할 때만 읽는다."""
from sqlalchemy import delete, select
from app.storage import credentials, db
from app.storage.models import PersonalOpenAIKey


def configured(subject: str) -> bool:
    return db.scalar(select(PersonalOpenAIKey.subject).where(PersonalOpenAIKey.subject == subject)) is not None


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


def set_key(subject: str, key: str) -> bool:
    if not subject or "\0" in subject or not credentials.valid_api_key(key):
        raise ValueError("개인 OpenAI API 키를 확인하세요.")
    try:
        # 기존 저장 형식을 유지하고, 다른 계정 행으로 옮겨도 복호화된 subject가 일치해야 쓸 수 있다.
        sealed = credentials.seal(f"{subject}\0{key}")
    except (OSError, RuntimeError, ValueError):
        raise ValueError("개인 OpenAI API 키를 저장할 수 없습니다. 잠시 후 다시 시도하세요.") from None
    with db.transaction() as session:
        record = session.get(PersonalOpenAIKey, subject)
        if record is None:
            session.add(PersonalOpenAIKey(subject=subject, credential=sealed))
        else:
            record.credential = sealed
    return True


def revoke(subject: str) -> None:
    """서버에 저장한 본인 키만 지운다. 공급자에서 발급한 키를 폐기하지는 않는다."""
    db.execute(delete(PersonalOpenAIKey).where(PersonalOpenAIKey.subject == subject))

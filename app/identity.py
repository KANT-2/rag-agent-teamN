"""팀에서 확인한 표시 이름. 저장된 실행자 계정 ID는 그대로 보존한다."""
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import TeamMember


def members() -> dict[str, str]:
    return {row["account"]: row["display_name"] for row in db.rows(select(TeamMember.account, TeamMember.display_name))}


def save(account: str, name: str) -> dict:
    name = name.strip()
    if not name or len(name) > 120 or any(ord(char) < 32 for char in name):
        raise ValueError("작성자 이름을 1~120자의 한 줄로 입력하세요.")
    now = utcnow().isoformat()
    statement = insert(TeamMember).values(account=account, display_name=name, updated_at=now)
    db.execute(statement.on_conflict_do_update(index_elements=[TeamMember.account],
                                              set_={"display_name": name, "updated_at": now}))
    return {"account": account, "display_name": name, "updated_at": now}


def display_name(account: str | None, names: dict | None = None) -> str:
    return (members() if names is None else names).get(account) or ("이름 미등록" if account else "기록 없음")


def matching_accounts(search: str) -> list[str]:
    query = search.strip().casefold()
    return [account for account, name in members().items() if query in name.casefold()]


def with_names(record: dict, names: dict | None = None) -> dict:
    names = members() if names is None else names
    return {**record, **{field + "_name": display_name(record[field], names)
                        for field in ("created_by", "owner", "updated_by", "saved_by") if field in record}}

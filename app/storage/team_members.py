"""이메일은 내부 식별자로만 쓰고, 팀에 고유한 닉네임을 저장한다."""
from sqlalchemy import select, union
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import TeamMember, Run, Experiment, IndexVersionRecord, RagWork, Job, AgentSubmission, ExperimentNote, NoteRevision

ADJECTIVES = "느긋한 부지런한 다정한 따뜻한 차분한 씩씩한 온화한 상냥한 명랑한 든든한 지혜로운 호기심많은 반가운 친절한 활기찬 평온한 꼼꼼한 용감한 밝은 산뜻한 너그러운 사려깊은 신중한 포근한".split()
ANIMALS = "수달 고래 토끼 사슴 여우 다람쥐 펭귄 돌고래 코알라 판다 알파카 고양이 강아지 참새 부엉이 두루미 물개 바다표범 기린 코끼리 거북 나비 종달새 백조".split()


def nickname_seed(owner: str) -> int:
    value = 2166136261
    for byte in owner.strip().lower().encode():
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


def _generated(account: str, used: set[str]) -> str:
    """이름을 정하지 않은 사람에게 보여 줄 닉네임. 저장하지 않고 매번 같은 값을 계산한다."""
    start, total = nickname_seed(account), len(ADJECTIVES) * len(ANIMALS)
    for step in range(total * 2):
        i = (start + step) % total
        nickname = f"{ADJECTIVES[i // len(ANIMALS)]} {ANIMALS[i % len(ANIMALS)]}"
        if step >= total:
            nickname += f" {step // total + 1}"
        if nickname not in used:
            return nickname
    return f"팀원 {start % 10000}"


def _names(session, owner: str) -> dict[str, str]:
    """계정별 표시 이름. 본인이 정한 이름이 우선이고, 나머지는 겹치지 않는 자동 닉네임."""
    columns = (Run.created_by, Experiment.owner, IndexVersionRecord.created_by, RagWork.owner,
               Job.owner, AgentSubmission.activated_by, ExperimentNote.created_by, ExperimentNote.updated_by, NoteRevision.saved_by)
    stored = {row.account: row.display_name for row in session.scalars(select(TeamMember))}
    authors = {value for value in session.scalars(union(*(select(col) for col in columns))) if value}
    accounts = sorted(a for a in authors | set(stored) | {owner} if not a.startswith("submission:"))
    used, names = set(stored.values()), {}
    for account in accounts:
        if account in stored:
            names[account] = stored[account]
        else:
            names[account] = _generated(account, used)
            used.add(names[account])
    return names


def members(owner: str) -> list[dict]:
    with db.transaction() as session:
        names = _names(session, owner)
    return [{"account": account, "display_name": name} for account, name in names.items()]


def profile(owner: str) -> dict:
    with db.transaction() as session:
        return {"account": owner, "display_name": _names(session, owner)[owner]}


def rename(owner: str, display_name: str) -> dict:
    display_name = " ".join(display_name.split())
    if not 2 <= len(display_name) <= 30 or "@" in display_name or any(ord(c) < 32 for c in display_name):
        raise ValueError("이메일 없이 2자에서 30자 사이의 닉네임을 적어 주세요.")
    with db.transaction() as session:
        others = {name for account, name in _names(session, owner).items() if account != owner}
        if display_name in others:
            raise ValueError("함께 쓰는 사람이 같은 닉네임을 사용해요. 다른 닉네임을 적어 주세요.")
        record = session.get(TeamMember, owner)
        if record is None:
            session.add(TeamMember(account=owner, display_name=display_name, updated_at=utcnow().isoformat()))
        else:
            record.display_name, record.updated_at = display_name, utcnow().isoformat()
    return {"account": owner, "display_name": display_name}

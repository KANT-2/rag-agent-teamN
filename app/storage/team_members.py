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


def _ensure(session, owner: str) -> dict:
    record = session.get(TeamMember, owner)
    if record is None:
        used = set(session.scalars(select(TeamMember.nickname)))
        start, total = nickname_seed(owner), len(ADJECTIVES) * len(ANIMALS)
        step = 0
        while True:
            i = (start + step) % total
            nickname = f"{ADJECTIVES[i // len(ANIMALS)]} {ANIMALS[i % len(ANIMALS)]}"
            if step >= total:
                nickname += f" {step // total + 1}"
            if nickname not in used:
                break
            step += 1
        record = TeamMember(owner=owner, nickname=nickname, created_at=utcnow().isoformat())
        session.add(record)
        session.flush()
    return {"owner": record.owner, "nickname": record.nickname}


def ensure(owner: str) -> dict:
    with db.transaction() as session:
        return _ensure(session, owner)


def members(owner: str) -> list[dict]:
    # 기존 실행자도 첫 조회 때 등록한다. 정렬과 직렬 쓰기로 충돌을 결정적으로 해소한다.
    columns = (Run.created_by, Experiment.owner, IndexVersionRecord.created_by, RagWork.owner,
               Job.owner, AgentSubmission.activated_by, ExperimentNote.created_by, ExperimentNote.updated_by, NoteRevision.saved_by)
    with db.transaction() as session:
        authors = {value for value in session.scalars(union(*(select(col) for col in columns))) if value}
        for author in sorted(authors | {owner}):
            if not author.startswith("submission:"):
                _ensure(session, author)
        return [{"owner": row.owner, "nickname": row.nickname}
                for row in session.scalars(select(TeamMember).order_by(TeamMember.created_at, TeamMember.owner))]


def rename(owner: str, nickname: str) -> dict:
    nickname = " ".join(nickname.split())
    if not 2 <= len(nickname) <= 30 or "@" in nickname or any(ord(c) < 32 for c in nickname):
        raise ValueError("이메일 없이 2자에서 30자 사이의 닉네임을 적어 주세요.")
    with db.transaction() as session:
        _ensure(session, owner)
        if session.scalar(select(TeamMember.owner).where(TeamMember.nickname == nickname, TeamMember.owner != owner)):
            raise ValueError("함께 쓰는 사람이 같은 닉네임을 사용해요. 다른 닉네임을 적어 주세요.")
        session.get(TeamMember, owner).nickname = nickname
    return {"owner": owner, "nickname": nickname}

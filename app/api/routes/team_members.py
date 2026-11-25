"""팀 닉네임 조회와 본인 닉네임 변경."""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.api.deps import Owner, http_errors
from app.storage import team_members

router = APIRouter()


@router.get("/team-members")
def members(owner: Owner) -> list[dict]:
    return team_members.members(owner)


class Nickname(BaseModel):
    nickname: str = Field(min_length=2, max_length=30)


@router.put("/team-members/me")
def rename(req: Nickname, owner: Owner) -> dict:
    with http_errors():
        return team_members.rename(owner, req.nickname)

"""팀원 표시 이름. 응답 형식은 PR #14(팀 공용 실험 이력)와 같다."""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.api.deps import Owner, http_errors
from app.storage import team_members

router = APIRouter()


@router.get("/team-members")
def members(owner: Owner) -> list[dict]:
    return team_members.members(owner)


@router.get("/team-members/me")
def my_name(owner: Owner) -> dict:
    return team_members.profile(owner)


class Profile(BaseModel):
    display_name: str = Field(min_length=2, max_length=30)


@router.put("/team-members/me")
def rename(req: Profile, owner: Owner) -> dict:
    with http_errors():
        return team_members.rename(owner, req.display_name)

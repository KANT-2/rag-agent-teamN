"""팀원 표시 이름. 계정 연결은 로그인한 본인이 관리한다."""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app import identity
from app.api.deps import Owner, http_errors

router = APIRouter(prefix="/team-members")


@router.get("")
def list_members() -> list[dict]:
    return [{"account": account, "display_name": name} for account, name in identity.members().items()]


@router.get("/me")
def my_name(owner: Owner) -> dict:
    return {"account": owner, "display_name": identity.members().get(owner, "")}


class Profile(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)


@router.put("/me")
def save_name(req: Profile, owner: Owner) -> dict:
    with http_errors():
        return identity.save(owner, req.display_name)

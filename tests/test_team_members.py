import pytest
from app.schemas.models import utcnow
from app.storage import db, team_members
from app.storage.models import TeamMember


def test_generated_nicknames_are_stable_unique_and_hide_emails(lab_env, monkeypatch):
    assert len(team_members.ADJECTIVES) >= 20 and len(team_members.ANIMALS) >= 20
    monkeypatch.setattr(team_members, "nickname_seed", lambda owner: 7)
    first = team_members.profile("alice@example.test")
    # 같은 씨앗이어도 목록 안에서는 겹치지 않는다
    assert team_members._generated("bob@example.test", {first["display_name"]}) != first["display_name"]
    assert team_members.profile("alice@example.test") == first
    assert "@" not in first["display_name"]
    assert all(not row["account"].startswith("submission:") for row in team_members.members("alice@example.test"))


def test_names_people_already_chose_win_over_generated_ones(lab_env):
    # PR #14 가 운영 DB 에 저장한 표시 이름 형식 그대로
    db.add(TeamMember(account="carol@example.test", display_name="정민", updated_at=utcnow().isoformat()))
    assert team_members.profile("carol@example.test") == {"account": "carol@example.test", "display_name": "정민"}
    assert {"account": "carol@example.test", "display_name": "정민"} in team_members.members("dave@example.test")


def test_rename_saves_display_name_and_rejects_duplicates_and_emails(lab_env):
    assert team_members.rename("alice@example.test", "다정한 고래")["display_name"] == "다정한 고래"
    assert team_members.profile("alice@example.test")["display_name"] == "다정한 고래"
    assert team_members.rename("alice@example.test", "느긋한 수달")["display_name"] == "느긋한 수달"
    with pytest.raises(ValueError):
        team_members.rename("bob@example.test", "느긋한 수달")
    with pytest.raises(ValueError):
        team_members.rename("bob@example.test", "bob@example.test")

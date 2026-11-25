import pytest
from app.storage import team_members


def test_nicknames_are_stable_unique_persisted_and_editable(lab_env, monkeypatch):
    assert len(team_members.ADJECTIVES) >= 20 and len(team_members.ANIMALS) >= 20
    monkeypatch.setattr(team_members, "nickname_seed", lambda owner: 7)
    first = team_members.ensure("alice@example.test")
    second = team_members.ensure("bob@example.test")
    assert first["nickname"] != second["nickname"]
    assert team_members.ensure("alice@example.test") == first
    assert "@" not in first["nickname"]
    assert team_members.rename("alice@example.test", "다정한 고래")["nickname"] == "다정한 고래"
    assert team_members.ensure("alice@example.test")["nickname"] == "다정한 고래"
    with pytest.raises(ValueError):
        team_members.rename("bob@example.test", "다정한 고래")
    with pytest.raises(ValueError):
        team_members.rename("bob@example.test", "bob@example.test")
    assert all(not row["owner"].startswith("submission:") for row in team_members.members("alice@example.test"))

"""팀원 별명: 자동으로 만든 이름과 저장한 이름, 운영 CLI."""
import pytest

from app.storage import team_members

A, B = "member-a@example.test", "member-b@example.test"


def test_saved_nickname_replaces_the_generated_one(lab_env):
    generated = team_members.profile(A)["display_name"]
    assert generated
    team_members.rename(A, "작성자 가")
    assert team_members.profile(A)["display_name"] == "작성자 가"
    team_members.rename(A, "작성자 가 변경")
    assert team_members.profile(A)["display_name"] == "작성자 가 변경"


def test_operator_cli_uses_main_nickname_rules(lab_env, monkeypatch, capsys):
    from scripts.team_members import main
    monkeypatch.setattr("sys.argv", ["team_members", A, "  작성자   가  "])
    main()
    assert team_members.profile(A)["display_name"] == "작성자 가"
    assert "작성자 가" in capsys.readouterr().out
    for name in ("가", "가" * 31, A, "작성자 가"):
        monkeypatch.setattr("sys.argv", ["team_members", B, name])
        with pytest.raises(ValueError):
            main()

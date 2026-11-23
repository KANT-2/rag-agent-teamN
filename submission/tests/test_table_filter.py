from rag_agent.table_filter import filter_rows

# 설명서 사양표 모양을 흉내 낸 가짜 표 (값은 지어낸 것)
TABLE = "\n".join(
    [
        "전원 220 V AC 60 Hz",
        "소비 전력 피크 약 900 W",
        "(평균) 인쇄 • (HL-L2464DW/DCP-L2605DW)",
        "25 °C에서 약 400 W",
        "• (DCP-L2640DW/MFC-L2805DW/MFC-L2880DW)",
        "25 °C에서 약 450 W",
        "복사 • (HL-L2464DW/MFC-L2805DW)",
        "25 °C에서 약 480 W",
        "• (MFC-L2920DW)",
        "25 °C에서 약 500 W",
        "무게 10 kg",
    ]
)


def test_keeps_only_rows_for_question_model():
    out, removed = filter_rows(TABLE, ["MFC-L2805DW"])
    assert "약 400 W" not in out  # HL-L2464DW/DCP-L2605DW 값
    assert "약 450 W" in out and "약 480 W" in out  # MFC-L2805DW 가 들어 있는 행
    assert "약 500 W" not in out  # 형제 모델 전용 값
    assert "(평균) 인쇄" in out  # 행 이름은 남김
    assert "무게 10 kg" in out and "전원 220 V AC 60 Hz" in out  # 표 밖 줄은 그대로
    assert removed == 4


def test_no_model_means_no_change():
    assert filter_rows(TABLE, []) == (TABLE, 0)


def test_two_models_keep_rows_for_either():
    out, _ = filter_rows(TABLE, ["HL-L2464DW", "DCP-L2640DW"])
    assert "약 400 W" in out and "약 450 W" in out and "약 480 W" in out
    assert "약 500 W" not in out

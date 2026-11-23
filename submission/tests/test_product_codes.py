from rag_agent.product_codes import detect_models


def test_korean_particle_right_after_code():
    found = detect_models("MFC-L2805DW의 피크 소비 전력은 얼마입니까?")
    assert found.targets == ["MFC-L2805DW"]
    assert found.document_ids == ["MAN-LASER-CVL2508"]


def test_two_models_and_loose_spelling():
    found = detect_models("dcp t830dw와 DCP-T835DW의 차이는?")
    assert found.targets == ["DCP-T830DW", "DCP-T835DW"]
    assert found.document_ids == ["MAN-INKJET-CVT830"]


def test_models_from_both_manuals():
    found = detect_models("HL-L2464DW와 MFC-T930DW 중 팩스가 되는 건?")
    assert found.targets == ["HL-L2464DW", "MFC-T930DW"]
    assert found.document_ids == ["MAN-LASER-CVL2508", "MAN-INKJET-CVT830"]


def test_sibling_models_are_not_targets():
    found = detect_models("MFC-L2880DW와 MFC-L2880DWXL, DCP-T536DW 토너")
    assert found.targets == []
    assert found.others == ["MFC-L2880DW", "MFC-L2880DWXL", "DCP-T536DW"]


def test_no_model():
    found = detect_models("용지 걸림이 발생했을 때 해결 방법")
    assert found.targets == [] and found.others == []

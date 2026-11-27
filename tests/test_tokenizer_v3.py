"""Versioned lexical recall without changing saved Kiwi configurations."""
from types import SimpleNamespace

import pytest

from app.core.retrieval.bm25 import BM25Index
from app.operators.retrieval_tokenizers import _prefix_compounds, tokenize, tokenize_many
from app.operators.retrieve_ops import BM25Params, _bm25_queries


def test_legacy_mode_keeps_reproducible_tokenization():
    assert tokenize("제품을 재설정하면") == ["제품", "설정"]
    assert tokenize("Wi-Fi") == ["wi", "fi"]
    assert tokenize("와이파이") == ["와이파이"]
    assert BM25Params().tokenizer == "kiwi"


@pytest.mark.parametrize("text,compound,base", [
    ("제품을 재설정하면", "재설정", "설정"),
    ("서비스를 재부팅합니다", "재부팅", "부팅"),
    ("기능을 비활성화합니다", "비활성", "활성"),
])
def test_v3_preserves_semantic_prefixes_and_existing_stems(text, compound, base):
    actual = tokenize(text, "kiwi_v3")
    assert compound in actual and base in actual
    assert compound not in tokenize(text, "kiwi")


@pytest.mark.parametrize("text", ["Wi-Fi", "wifi", "Wi Fi", "Wi‑Fi", "와이파이", "와이파이에서"])
def test_v3_wireless_spellings_share_a_token(text):
    actual = tokenize(text, "kiwi_v3")
    assert actual.count("wifi") == 1
    assert not {"wi", "fi", "와이파이"}.intersection(actual)


def test_v3_does_not_match_wireless_names_inside_longer_ascii_identifiers():
    assert "wifi" not in tokenize("xwifi wifidriver Wi-Fi6", "kiwi_v3")


def test_v3_preserves_model_filter_contract_and_error_codes():
    text = "MFC-T930DW에서 TS-05와 와이파이를 확인하고 재설정합니다"
    p = BM25Params(tokenizer="kiwi_v3", model_terms="filter_only")
    assert "MFC-T930DW" in _bm25_queries(text, p, [])[0][2]
    words = _bm25_queries(text, p, ["MFC-T930DW"])[0][2]
    assert "MFC-T930DW" not in words
    assert {"TS-05", "wifi", "재설정"} <= set(words)


def test_prefix_combining_respects_source_gaps_and_emits_a_chain_once():
    def t(form, tag, start):
        return SimpleNamespace(form=form, tag=tag, start=start, len=len(form))
    assert _prefix_compounds([t("재", "XPN", 0), t("설정", "NNG", 2)]) == []
    assert _prefix_compounds([t("재", "XPN", 0), t("-", "SO", 1), t("설정", "NNG", 2)]) == []
    assert _prefix_compounds([t("초", "XPN", 0), t("고", "XPN", 1), t("속도", "NNG", 2)]) == ["초고속도"]


def test_v3_ranks_reset_evidence_over_unrelated_settings():
    texts = ["프린터 설정에서 용지 설정을 변경합니다.", "제품 재설정은 저장한 작업을 초기화합니다."]
    bm = BM25Index(["settings", "reset"], tokenize_many(texts, "kiwi_v3"))
    hits = bm.search(tokenize("제품을 재설정하면 저장한 작업은 어떻게 되나요?", "kiwi_v3"), 2)
    assert hits[0]["chunk_id"] == "reset"
    assert "재설정" in hits[0]["contributions"]


def test_v3_retrieves_english_wireless_evidence_from_korean_spelling():
    bm = BM25Index(["wireless", "paper"], tokenize_many(["Wi-Fi 연결", "용지 설정"], "kiwi_v3"))
    assert bm.search(tokenize("와이파이", "kiwi_v3"), 1)[0]["chunk_id"] == "wireless"
    assert tokenize_many([], "kiwi_v3") == []


def test_index_loader_accepts_operator_tokenizer_and_isolates_its_cache(monkeypatch):
    from app.pipeline import index_store

    idx = SimpleNamespace(indexes={"chunk": SimpleNamespace(texts=["source"], chunk_ids=["one"])},
                          primary_index=lambda: "chunk")
    monkeypatch.setattr(index_store, "load_index", lambda _: idx)
    calls = []

    def first(texts, mode):
        calls.append("first")
        return [["first"] for _ in texts]

    def second(texts, mode):
        calls.append("second")
        return [["second"] for _ in texts]

    try:
        a = index_store.load_bm25("extension-fixture", "custom", tokenize_many_fn=first)
        b = index_store.load_bm25("extension-fixture", "custom", tokenize_many_fn=second)
        assert a.search(["first"], 1)[0]["chunk_id"] == "one"
        assert b.search(["first"], 1) == []
        assert b.search(["second"], 1)[0]["chunk_id"] == "one"
        assert index_store.load_bm25("extension-fixture", "custom", tokenize_many_fn=first) is a
        assert calls == ["first", "second"]
    finally:
        index_store.load_bm25.cache_clear()
        index_store._tokens.cache_clear()

"""Frozen legacy prompt bytes and a separate, domain-neutral document operator."""
import hashlib
from types import SimpleNamespace

import pytest

from app.core.generation import prompts
from app.operators.answer_ops import (
    DocumentPromptParams,
    ManualParams,
    document_qa,
    manual_qa,
)
from app.policies import prompt_templates as policies
from app.schemas.models import ContextRecord


def context(entity="Acme Ltd", text="Annual leave is 24 days per calendar year."):
    return ContextRecord(chunk_id="policy-1", source_file="policy.pdf", pdf_pages=[4], printed_pages=["3"],
                         section_title="Leave policy", applicable_models=[entity], text=text, token_count=20)


def runtime(entity="Acme Ltd", mode="rag"):
    return SimpleNamespace(mode=mode, query=SimpleNamespace(detected_models=[entity]))


def test_legacy_prompt_text_hashes_and_compatibility_exports_are_unchanged():
    expected = {
        "v1": "7572dc30c6067e76b48096f14941deff2cb4da429088bd19c3191b45733f2f89",
        "v2": "ebb5f62190f7329f5dd738a6d6dd228d8e0fb91777d1e5b40ce4e42acefd7aa0",
        "v3": "c07448b865788841280492c2ea0a149aa5c2daef8fa193ac2bec1f76f3b016b2",
        "v4": "6e45a1cfdff4c411bbf1d1a055244c2daac69af2ffdc13dac0c5ec1326c85e0a",
    }
    assert prompts.SYSTEM_PROMPTS is policies.SYSTEM_PROMPTS
    assert {v: hashlib.sha256(s.encode()).hexdigest() for v, s in prompts.SYSTEM_PROMPTS.items()} == expected
    assert hashlib.sha256(prompts.LLM_ONLY_SYSTEM.encode()).hexdigest() == "f595685b582e503aecbc3ad39842e46cebe0b2794b95016a8f031ab52255211c"
    assert hashlib.sha256(prompts.RAG_USER_TEMPLATE.encode()).hexdigest() == "96ffde1f890dc6399d81ec264347e87f55b31005a91375ebbdfefd2aa8a198e7"
    assert prompts.ABSTAIN_PHRASES is policies.ABSTAIN_PHRASES


@pytest.mark.parametrize("version", ["v1", "v2", "v3"])
def test_legacy_manual_message_format_and_llm_only_behavior_are_identical(version):
    record = context("MODEL-A", "용지 종류를 선택합니다.")
    question = "용지 설정은?"
    messages, labels = manual_qa(question, [record], ManualParams(version=version), runtime("MODEL-A"))
    assert messages == [
        {"role": "system", "content": policies.SYSTEM_PROMPTS[version]},
        {"role": "user", "content": "[근거]\n[C1] 섹션: Leave policy\n적용 모델: MODEL-A\n내용:\n용지 종류를 선택합니다.\n\n질문 대상 모델: MODEL-A\n[질문]\n용지 설정은?"},
    ]
    assert labels == {"C1": "policy-1"}
    bare, bare_labels = manual_qa(question, [record], ManualParams(version=version), runtime("MODEL-A", "llm_only"))
    assert bare == [{"role": "system", "content": policies.LLM_ONLY_SYSTEM}, {"role": "user", "content": question}]
    assert bare_labels == {}


def test_document_prompt_uses_business_entities_and_preserves_source_values():
    messages, labels = document_qa("How much annual leave does Acme Ltd provide?", [context()],
                                   DocumentPromptParams(), runtime())
    assert "Brother" not in str(messages)
    assert "otherwise use the language of the question" in messages[0]["content"]
    assert "Applicable entities: Acme Ltd" in messages[1]["content"]
    assert "Question entities: Acme Ltd" in messages[1]["content"]
    assert prompts.context_blocks(messages[1]["content"]) == [("C1", "Annual leave is 24 days per calendar year.")]
    assert labels == {"C1": "policy-1"}


def test_document_prompt_supports_an_explicit_language_and_research_scope():
    record = context("Trial AX", "The endpoint was measured at 12 weeks in adults.")
    messages, _ = document_qa("When was the study endpoint measured?", [record],
                              DocumentPromptParams(language="French"), runtime("Trial AX"))
    assert "Configured response language: French." in messages[0]["content"]
    assert "12 weeks in adults" in messages[1]["content"]
    assert "Question entities: Trial AX" in messages[1]["content"]
    assert "Brother" not in str(messages)
    assert "If the supplied evidence conflicts" in messages[0]["content"]
    assert "table headings, row and column associations, units, footnotes" in messages[0]["content"]


def test_document_llm_only_has_generic_role_and_language_without_legacy_override():
    messages, labels = document_qa("Summarize the policy.", [], DocumentPromptParams(language="English"),
                                   runtime(mode="llm_only"))
    assert messages[0]["content"] == policies.DOCUMENT_LLM_ONLY_SYSTEM + "\nConfigured response language: English."
    assert "Brother" not in str(messages)
    assert labels == {}


def test_document_policy_version_is_separate_from_manual_versions():
    assert DocumentPromptParams().model_dump() == {"version": "v1"}
    with pytest.raises(ValueError):
        DocumentPromptParams(version="v3")
    assert ManualParams(version="v3").version == "v3"


def test_condition_check_changes_only_multi_part_manual_prompts():
    params = ManualParams(version="v4", check_conditions=True)
    for q, needs_check in [("잉크를 어떻게 넣나요?", False), ("잉크 용량과 수명을 각각 알려 주세요.", True)]:
        original, labels = manual_qa(q, [context()], ManualParams(version="v4"), runtime())
        new, new_labels = manual_qa(q, [context()], params, runtime())
        assert new_labels == labels
        assert new[1] == original[1]
        assert (policies.CONDITION_CHECK in new[0]["content"]) == needs_check
        assert (new == original) == (not needs_check)
    assert ManualParams(version="v4").model_dump() == {"version": "v4"}


def test_compact_scope_preserves_source_body_other_model_and_unknown_scope():
    record = context("A", "B 전용 기능은 지원하지 않습니다.").model_copy(update={"applicable_models": ["A", "B"]})
    other = context("C", "별도 기능").model_copy(update={"chunk_id": "other"})
    unknown = context("A", "공통 정보").model_copy(update={"chunk_id": "unknown", "applicable_models": []})
    params = ManualParams(version="v4", compact_scope=True)
    texts, labels = manual_qa("두 기능을 각각 비교해 주세요.", [record, other, unknown], params, runtime("A"))
    assert "질문 대상 중 적용 모델: A\n" in texts[1]["content"]
    assert "적용 모델: C\n" in texts[1]["content"] and "적용 모델: 불명확\n" in texts[1]["content"]
    assert "B 전용 기능은 지원하지 않습니다." in texts[1]["content"]
    assert record.applicable_models == ["A", "B"] and labels["C1"] == record.chunk_id
    simple, _ = manual_qa("기능은?", [record], params, runtime("A"))
    assert "적용 모델: A, B\n" in simple[1]["content"]

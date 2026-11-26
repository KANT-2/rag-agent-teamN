"""홈 질문은 기존 작업 API에서 같은 온라인 파이프라인을 실행한다."""
from sqlalchemy.exc import NoResultFound
from app.config import PipelineConfig, baseline_config, get_settings
from app.pipeline.online import run_query
from app.pipeline.presets import bind_to_index
from app.storage.index_records import get_index_row, index_is_visible
from app.submission.selection import active_submission


def ask(question: str, index_version: str, owner: str, key: str | None) -> dict:
    active = active_submission()
    official = bool(active and active["index_version"] == index_version)
    row = get_index_row(index_version)
    if row is None or row["status"] != "ready" or not (official or index_is_visible(index_version, owner)):
        raise NoResultFound("준비된 색인을 찾을 수 없어요. 데이터 준비에서 검색용 변환을 마쳐 주세요.")
    cfg = PipelineConfig.model_validate(active["config"]) if official else bind_to_index(baseline_config(), row["pipeline"])[0]
    has_key = bool(key or get_settings().openai_api_key)
    if not has_key:
        # 키 없이도 같은 색인의 단어 검색으로 문단을 보여 준다.
        data = cfg.model_dump()
        leaf = data["chunking"]["levels"][-1]["name"]
        index = next((item for item in data["indexes"] if item["level"] == leaf), data["indexes"][-1])
        data.update(query=[], post=[], retrieval=[{"name": "search", "retrievers": [
            {"op": "bm25", "params": {"index": index["name"]}}], "top_k": 5}])
        cfg = PipelineConfig.model_validate(data)
    return run_query(question, cfg, index_version, created_by=owner, generate=has_key,
                     openai_api_key=key, shared_submission=official)

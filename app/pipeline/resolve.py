"""화면이 편집 중인 설정을 검사하고, 실제로 쓸 설정(고른 인덱스·빠른 조정 반영)으로 맞춘다."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import ValidationError

from app.config import PipelineConfig, index_version_id
from app.pipeline.offline import (
    current_dataset_version,
    get_index_row,
    latest_index_version,
    list_pdfs,
)
from app.pipeline.presets import apply_quick, bind_to_index, default_online
from app.pipeline.validation import readable_errors

Scope = Literal["all", "offline", "chunking"]


def shared_index_pipeline(index_version: str) -> dict[str, Any]:
    """팀이 함께 쓰는(개인 작업이 아닌) 준비된 인덱스의 설정 {parse, chunking, indexes}. 없으면 KeyError."""
    row = get_index_row(index_version)
    if row is None or row["work_id"] is not None or row["status"] != "ready":
        raise KeyError(f"인덱스 {index_version} 가 없습니다.")
    return row["pipeline"]


def config_for_index(config: dict[str, Any], index_version: str, quick: dict[str, Any] | None = None
                     ) -> tuple[PipelineConfig, list[str]]:
    """요청 설정의 인덱스 부분을 실제 인덱스의 것으로 바꾸고(기록되는 설정 = 실제 실행) 빠른 조정을 더한다.
    반환: (설정, 바꾼 내용 안내)."""
    cfg, notes = bind_to_index(PipelineConfig.model_validate(config), shared_index_pipeline(index_version))
    return (apply_quick(cfg, **quick) if quick else cfg), notes


def _scoped(config: dict[str, Any], scope: Scope) -> dict[str, Any]:
    """offline·chunking: 검색 단계는 아직 편집하지 않으므로 인덱스 구조에 맞는 기본값으로 바꿔 검사한다.
    chunking 이면 맨 아래 계층을 미리보기 인덱스 하나로 둔다."""
    if scope == "all":
        return config
    data = dict(config)
    if scope == "chunking":
        leaf = data["chunking"]["levels"][-1]["name"]
        data["indexes"] = [{"name": "preview", "level": leaf}]
    data.update(default_online(data))
    data["post"] = []
    return data


def resolve(config: dict[str, Any], *, quick: dict[str, Any] | None = None, index_version: str | None = None,
            scope: Scope = "all") -> dict[str, Any]:
    """설정 검사 + 기본값 채우기 + 해시·인덱스 버전. 잘못된 설정이면 ok=False 와 읽을 수 있는 오류 목록."""
    notes: list[str] = []
    try:
        cfg = PipelineConfig.model_validate(_scoped(config, scope))
        if index_version:
            cfg, notes = bind_to_index(cfg, shared_index_pipeline(index_version))
        if quick:
            cfg = apply_quick(cfg, **quick)
    except ValidationError as exc:
        return {"ok": False, "errors": readable_errors(exc)}
    except (KeyError, ValueError) as exc:
        return {"ok": False, "errors": [str(exc.args[0]) if exc.args else str(exc)]}
    iv = status = None
    if list_pdfs():
        iv = latest_index_version(index_version_id(cfg, current_dataset_version()))
        row = get_index_row(iv)
        status = row["status"] if row else None
    return {"ok": True, "errors": [], "notes": notes, "config": cfg.model_dump(), "config_hash": cfg.config_hash(),
            "index_version": iv, "index_status": status,
            "levels": [lv.name for lv in cfg.chunking.levels], "indexes": [ix.name for ix in cfg.indexes]}

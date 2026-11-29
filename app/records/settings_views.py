"""Read recorded configuration verbatim, alongside the schema of the installed operators."""
from functools import lru_cache

import yaml

from app import operators
from app.config import CacheConfig, ChunkingSpec, ChunkLevel, IndexSpec, PipelineConfig, QueryEmbeddingConfig, RetrievalStage
from app.records import compare, store
from app.records.files import iter_jsonl


def schema():
    def fields(properties):
        return {key: {k: spec[k] for k in ("title", "description", "default") if k in spec}
                for key, spec in properties.items()}

    entries = {f"{op['slot']}.{op['name']}": {
        "label": op["label"], "description": op["description"],
        "fields": fields(op["schema"].get("properties", {})),
    } for op in operators.catalog()}
    for key, model in (("cache", CacheConfig), ("query_embedding", QueryEmbeddingConfig), ("chunking", ChunkingSpec),
                       ("level", ChunkLevel), ("index", IndexSpec), ("retrieval", RetrievalStage), ("run", PipelineConfig)):
        entries[key] = {"fields": fields(model.model_json_schema()["properties"])}
    return entries


@lru_cache(maxsize=128)
def trace_links(blob: str, path: str):
    """Use actual row offsets. Build traces interleave documents, online traces repeat per question."""
    links = []
    first_question = None
    seen = set()
    trace_name = path.removeprefix("stages/").removesuffix(".jsonl")
    for number, row in enumerate(iter_jsonl(blob)):
        question = row.get("question_id"), row.get("repeat")
        if question[0] is not None:
            if first_question is not None and first_question != question:
                break
            first_question = question
        stage = row.get("stage") or trace_name
        operator = row.get("operator")
        inputs = row.get("input") or {}
        index = inputs.get("index") if isinstance(inputs, dict) else None
        if question[0] is None:
            identity = (stage, operator, str(index))
            if identity in seen:
                continue
            seen.add(identity)
        link = {"path": path, "row": number, "stage": stage, "operator": operator, "index": index,
                "seq": row.get("seq") or 0, "trace_key": f"{trace_name}#{number + 1}" if number else trace_name}
        if trace_name == "saved_retrieval_candidates" and isinstance(row.get("output"), dict):
            for branch, hits in row["output"].items():
                if isinstance(hits, list):
                    links.append({**link, "operator": f"retrieve.{branch}", "trace_key": f"{trace_name}/{branch}"})
        else:
            links.append(link)
    return links


def recorded_system(record_id, config):
    """Versioned prompts sometimes retain only the rendered system message in the trace."""
    prompt = config.get("prompt") if isinstance(config, dict) else None
    if not isinstance(prompt, dict) or "system" in (prompt.get("params") or {}):
        return None
    try:
        path = store.file_path(record_id, "stages/prompt_construction.jsonl")
    except store.NoResultFound:
        return None
    first = next(iter_jsonl(path), {})
    messages = (first.get("output") or {}).get("messages", [])
    return next((m["content"] for m in messages if isinstance(m, dict) and m.get("role") == "system" and isinstance(m.get("content"), str)), None)


def settings(record, config, stage_sources, baseline):
    record_id = record["record_id"]
    baseline = baseline or record.get("parent")
    raw = store.config_text(record_id)
    previous = store.config_text(baseline) if baseline else None
    prior_config = yaml.safe_load(previous) if previous else None
    pair = compare.settings_comparison(previous, raw)
    links = []
    if config:
        for path, owner in stage_sources.items():
            try:
                blob = store.file_path(owner["record_id"], path)
            except store.NoResultFound:
                continue
            links.extend(trace_links(str(blob), path))
    return {
        "config": config, "yaml": raw, "baseline": baseline, "baseline_config": prior_config,
        "generate": record["manifest"].get("generate"),
        "diff": pair["config"], "config_available": pair["config_available"], "stage_links": sorted(links, key=lambda link: link["seq"]),
        "recorded_system": recorded_system(record_id, config),
        "baseline_system": recorded_system(baseline, prior_config),
    }

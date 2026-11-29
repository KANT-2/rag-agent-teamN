import json

from app.records import presentation, settings_views, store
from app.records.files import RecordWriter


def test_settings_preserve_source_values_and_share_comparison(lab_env):
    def record(title, raw=None, parent=None, trace=None):
        writer = RecordWriter(lab_env / title)
        if raw:
            writer.write_text("config.yaml", raw)
        if trace:
            writer.write_text("stages/prompt_construction.jsonl", json.dumps(trace) + "\n")
        manifest = writer.finish(kind="attachment", title=title, author="alice", parent=parent,
                                 created_at="2026-11-29T00:00:00Z")
        store.ingest_directory(writer.dir, "alice")
        return manifest.record_id

    baseline = record("parent", "prompt: {op: document_qa, params: {version: v1}}\npost: []\n",
                      trace={"output": {"messages": [{"role": "system", "content": "Rendered system message"}]}})
    text = "A long system instruction.\n" * 1000
    config = {"prompt": {"op": "custom", "params": {"system": text, "user_template": "{question}"}},
              "post": [{"op": "min_score", "params": {"min_score": 0}}],
              "other": [None, "", False, {}, [], *range(75)]}
    raw = "# Saved YAML\r\n" + json.dumps(config, ensure_ascii=False) + "\r\n"
    child = record("child", raw, parent=baseline)
    result = presentation.content(child, "settings")
    assert result["baseline"] == baseline
    assert result["yaml"] == raw
    assert result["config"] == config
    assert result["baseline_config"]["prompt"]["op"] == "document_qa"
    assert result["baseline_system"] == "Rendered system message"
    assert result["diff"] == store.compare(baseline, child)["config"]
    assert result["diff"]["post"] == [[], ["min_score"]]
    assert result["config_available"] == {"a": True, "b": True}
    missing = presentation.content(record("empty"), "settings", baseline=baseline)
    assert missing["yaml"] is None and not missing["config"]
    assert not missing["config_available"]["b"] and missing["diff"] == {}


def test_setting_links_use_real_stage_offsets_and_registry_defaults(tmp_path):
    path = tmp_path / "steps.jsonl"
    rows = [{"question_id": q, "operator": "retrieve.dense", "input": {"index": index}}
            for q in ("one", "two") for index in ("coarse", "fine")]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    links = settings_views.trace_links(str(path), "stages/dense_retrieval.jsonl")
    assert [(link["row"], link["index"], link["trace_key"]) for link in links] == [
        (0, "coarse", "dense_retrieval"), (1, "fine", "dense_retrieval#2")]
    schema = settings_views.schema()
    assert schema["post.mmr"]["fields"]["lambda_"]["default"] == 0.7
    assert schema["cache"]["fields"]["enabled"]["default"] is True


def test_material_config_keeps_its_original_shape_and_navigation():
    from app.records.report_views import object_view, project
    config = {"parse": {"op": "manual", "params": {"content": "[literal]"}}, "post": []}
    wrapper = {"config": config, "selection": {"case": 1}}
    assert project("files/settings.json", wrapper)["config"] == config
    assert project("files/pipeline_config.json", config)["pipeline_config"] == config
    material = object_view(wrapper, '["config"]', 0, 20)
    assert material["pipeline_config"] == config
    assert {entry["key"] for entry in material["entries"]} == set(config)

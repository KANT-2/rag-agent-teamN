from app.experiments.transit import station_for_job


def test_failure_station_mapping_uses_explicit_stage_then_pipeline_progress():
    assert station_for_job({"kind": "work_step", "stage": "parse"})["key"] == "pdf"
    assert station_for_job({"kind": "data_version", "payload": {"stage": "chunking"}})["key"] == "chunking"
    assert station_for_job({"kind": "build_index", "progress": {"message": "파싱: manual.pdf"}})["key"] == "pdf"
    assert station_for_job({"kind": "build_index", "progress": {"message": "임베딩: 100 청크"}})["key"] == "embedding"
    assert station_for_job({"kind": "run_experiment"})["key"] == "experiments"

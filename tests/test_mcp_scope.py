import pytest
from sqlalchemy.exc import NoResultFound


def test_search_scope_keeps_frozen_documents_and_evidence_stage_priority(lab_env):
    from app.mcp import snapshots
    from app.storage import db
    from app.storage.models import McpSnapshot, WorkOutput

    files = ["manual-a.pdf", "manual-b.pdf"]
    stamp = "2026-11-24T00:00:00+00:00"
    for stage, rows in {
        "parse": [{"source_file": filename, "text": "shared keyword", "pdf_page": 1} for filename in files],
        "context": [{"source_file": files[1], "text": "shared keyword", "pdf_pages": [3]}],
    }.items():
        db.add(WorkOutput(attempt_id=stage, work_id="work", stage=stage, config={}, inputs={},
                          summary={"documents": {filename: {} for filename in files}}, payload={"rows": rows},
                          started_at=stamp, completed_at=stamp))
    for number, outputs in [(1, {"parse": "parse"}), (2, {"parse": "parse", "context": "context"})]:
        db.add(McpSnapshot(snapshot_id=f"pin_{number}", work_id="work", owner="alice", revision=number,
                           side="current", created_at=stamp, name=f"Frozen {number}", source_file=files[0],
                           question="question", outputs=outputs))
    library = snapshots.library("alice")["snapshots"]
    assert [row["snapshot_id"] for row in library] == ["pin_2", "pin_1"]
    assert all(row["source_files"] == files for row in library)
    scoped = snapshots.search_library("alice", "shared", snapshot_ids=["pin_2"], source_files=[files[1]])
    hit, = scoped["results"]
    assert (hit["snapshot_id"], hit["stage"], hit["source_file"]) == ("pin_2", "context", files[1])
    assert snapshots.fetch("pin_2", "context:0")["metadata"]["pdf_pages"] == [3]
    # Selecting a file absent from context must not silently switch to that pin's parse output.
    assert snapshots.search_library("alice", "shared", snapshot_ids=["pin_2"], source_files=[files[0]])["results"] == []
    hits = snapshots.search_library("alice", "shared", source_files=[files[0]])["results"]
    assert {hit["snapshot_id"] for hit in hits} == {"pin_1"}
    assert snapshots.read_stage("pin_1", "parse", 0, 8)["rows"][0]["source_file"] == files[0]
    assert snapshots.search_library("bob", "shared")["results"] == []
    with pytest.raises(NoResultFound):
        snapshots.search_library("bob", "shared", snapshot_ids=["pin_1"])

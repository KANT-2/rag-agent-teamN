"""사람이 쓰는 실험 결과 기록: 실행 전 생각(예상·반증 기준), 실행 후 관찰, 실패 원인, 채택·기각 결정.

자동 실행 기록(experiments·runs·eval_results·stage_traces)은 읽기만 하고 바꾸지 않는다. 기록은 experiment_notes 에 따로 둔다.

- 실험 하나에 기록 하나. 저장할 때는 보고 있던 revision 을 함께 보낸다. 그사이 다른 사람이 저장했으면 NoteConflict(409)
  로 거절하고 지금 서버 내용을 돌려준다 (조용히 덮어쓰지 않는다).
- 같은 request_id 로 다시 온 저장(연속 클릭, 응답을 못 받고 다시 보냄)은 한 번만 반영한다.
- 저장본은 모두 experiment_note_revisions 에 남는다.
- 실험을 만들 때 적은 목적·가설(experiments.purpose·hypothesis)은 여기서 바꾸지 않는다. 가설 없이 만든 예전 실험만 기록에
  가설을 보탤 수 있고, 언제(실행 전/후) 적었는지 함께 남는다.
- 실행 전에 적은 예상 결과·반증 기준은 실험이 실행된 뒤에는 바꿀 수 없다 (사후 해석으로 덮어쓰지 않게).
- 근거로 고른 실행·Trace 는 이 실험의 것인지 확인하고, 지표 값은 서버가 실험 요약에서 그대로 옮겨 적는다 (손으로 적은 수치 X).

실패 원인 코드(F-PARSE 등)는 팀 내부 진단 분류이며 공식 대회 오류 코드가 아니다.
"""
from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.config import PipelineConfig
from app.errors import Conflict
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db

FAILURE_CODES: dict[str, str] = {
    "F-PARSE": "파싱", "F-CHUNK": "청킹", "F-INDEX": "임베딩·인덱스", "F-RETR": "검색", "F-RERANK": "재순위",
    "F-GEN": "답변 생성", "F-CITE": "근거·인용", "F-ABSTAIN": "답변 보류", "F-RUNTIME": "실행·API·인프라",
    "F-EVAL": "평가 해석", "F-OTHER": "기타 (직접 서술)",
}
PRE_FIELDS = ("hypothesis", "expected_result", "falsification_criteria")
NOT_STARTED = ("created", "queued")

LongText = Annotated[str, StringConstraints(max_length=20_000)]
ShortText = Annotated[str, StringConstraints(max_length=300)]
FailureCode = Literal["F-PARSE", "F-CHUNK", "F-INDEX", "F-RETR", "F-RERANK", "F-GEN", "F-CITE", "F-ABSTAIN",
                      "F-RUNTIME", "F-EVAL", "F-OTHER"]


class Cause(BaseModel):
    """실패 원인 하나. suspected=추정, verified=확인됨 (확인됨이면 무엇으로 확인했는지 적어야 한다)."""
    model_config = ConfigDict(extra="forbid")
    code: FailureCode
    status: Literal["suspected", "verified"] = "suspected"
    detail: LongText = ""

    @model_validator(mode="after")
    def _explained(self) -> Cause:
        if self.status == "verified" and not self.detail.strip():
            raise ValueError(f"{self.code}: 확인된 원인에는 확인한 방법·근거를 적으세요.")
        if self.code == "F-OTHER" and not self.detail.strip():
            raise ValueError("F-OTHER: 기타 원인은 내용을 직접 적으세요.")
        return self


class Evidence(BaseModel):
    """판단 근거. run·trace 는 이 실험의 실행이어야 하고, metric 은 실험 요약의 지표 이름이다."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["run", "trace", "metric", "search", "other"]
    ref: ShortText = ""
    note: LongText = ""
    # 아래는 서버가 채운다 (보낸 값은 무시)
    value: float | None = None
    question: str | None = None
    trace_id: str | None = None
    attempt: str | None = None


class NoteContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # 실행 전 생각
    hypothesis: LongText = ""               # 실험에 가설이 없을 때만 (예전 실험)
    expected_result: LongText = ""
    falsification_criteria: LongText = ""
    # 실행 후 결과
    observed_result: LongText = ""
    unexpected: LongText = ""
    verdict: Literal["", "success", "partial", "failure", "inconclusive"] = ""
    causes: list[Cause] = Field(default_factory=list, max_length=30)
    evidence: list[Evidence] = Field(default_factory=list, max_length=50)
    # 의사결정
    decision: Literal["", "adopt", "reject", "hold"] = ""
    decision_rationale: LongText = ""
    next_plan: LongText = ""
    revalidate: bool | None = None
    next_experiment_id: ShortText = ""


class SaveNote(NoteContent):
    base_revision: int = Field(0, ge=0)     # 편집을 시작할 때 본 revision (새 기록이면 0)
    request_id: Annotated[str, StringConstraints(max_length=100)] = ""
    author: ShortText = ""                  # 로그인하지 않았을 때 적은 이름


class NoteConflict(Conflict):
    def __init__(self, message: str, current: dict[str, Any] | None):
        super().__init__(message)
        self.current = current


# ---------------------------------------------------------------------------
# 조회
# ---------------------------------------------------------------------------
def _experiment(conn: sqlite3.Connection, exp_id: str) -> dict[str, Any]:
    row = db.row_to_dict(conn.execute("SELECT * FROM experiments WHERE experiment_id=?", (exp_id,)).fetchone(),
                         ("changed_fields", "summary", "notes"))
    if row is None:
        raise KeyError("실험을 찾을 수 없습니다.")
    return row


def _note_row(conn: sqlite3.Connection, exp_id: str) -> dict[str, Any] | None:
    row = db.row_to_dict(conn.execute("SELECT * FROM experiment_notes WHERE experiment_id=?", (exp_id,)).fetchone(),
                         ("content",))
    if row is None:
        return None
    row["content"] = NoteContent.model_validate(row["content"]).model_dump()
    return row


def _public(note: dict[str, Any] | None) -> dict[str, Any] | None:
    if note is None:
        return None
    return {k: v for k, v in note.items() if k != "last_request_id"}


def _pre_locked(note: dict[str, Any] | None, exp: dict[str, Any]) -> bool:
    return bool(note and note["pre_recorded_status"] in NOT_STARTED and exp["status"] not in NOT_STARTED)


def _context(conn: sqlite3.Connection, exp: dict[str, Any], note: dict[str, Any] | None) -> dict[str, Any]:
    """기록 화면 머리에 보여 줄 실행 사실 (지금 실행 시도 기준). 값은 모두 DB 에서 읽은 그대로다."""
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n, MIN(created_at) AS first, MAX(created_at) AS last FROM runs "
        "WHERE experiment_id=? AND experiment_attempt IS ? GROUP BY status", (exp["experiment_id"], exp["active_attempt"]),
    ).fetchall()
    attempts = conn.execute("SELECT COUNT(DISTINCT experiment_attempt) FROM runs WHERE experiment_id=?",
                            (exp["experiment_id"],)).fetchone()[0]
    firsts = [r["first"] for r in rows if r["first"]]
    lasts = [r["last"] for r in rows if r["last"]]
    summary = exp.get("summary") or {}
    return {
        "attempt": exp["active_attempt"],
        "attempts": attempts,
        "run_count": sum(r["n"] for r in rows),
        "run_statuses": {r["status"]: r["n"] for r in rows},
        "first_run_at": min(firsts) if firsts else None,
        "last_run_at": max(lasts) if lasts else None,
        "has_metrics": any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in summary.values()),
        # 실행 결과를 보고 저장한 기록인데 그 뒤 다시 실행됨 (실행 전 기록은 해당 없음)
        "stale": bool(note and note["experiment_attempt"] and note["experiment_attempt"] != exp["active_attempt"]),
        "pre_locked": _pre_locked(note, exp),
        "hypothesis_source": "experiment" if (exp.get("hypothesis") or "").strip() else
                             ("note" if note and note["content"]["hypothesis"].strip() else None),
    }


def _experiment_view(exp: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in exp.items() if k != "config_yaml"}


def get_note(exp_id: str) -> dict[str, Any]:
    conn = db.get_conn()
    exp = _experiment(conn, exp_id)
    note = _note_row(conn, exp_id)
    return {"experiment": _experiment_view(exp), "note": _public(note), "context": _context(conn, exp, note),
            "failure_codes": FAILURE_CODES}


def list_notes() -> list[dict[str, Any]]:
    """실험 목록에 붙일 기록 요약."""
    return db.query("SELECT experiment_id, revision, updated_at, updated_by, verdict, decision FROM experiment_notes "
                    "ORDER BY updated_at DESC")


def revisions(exp_id: str) -> list[dict[str, Any]]:
    conn = db.get_conn()
    _experiment(conn, exp_id)
    return db.query("SELECT r.revision, r.saved_at, r.saved_by, r.experiment_attempt, r.content "
                    "FROM experiment_note_revisions r JOIN experiment_notes n USING (note_id) "
                    "WHERE n.experiment_id=? ORDER BY r.revision DESC", (exp_id,), json_cols=("content",))


# ---------------------------------------------------------------------------
# 저장
# ---------------------------------------------------------------------------
def _check_pre(exp: dict[str, Any], note: dict[str, Any] | None, new: dict[str, Any], old: dict[str, Any]) -> None:
    if (exp.get("hypothesis") or "").strip() and new["hypothesis"].strip() and new["hypothesis"] != old["hypothesis"]:
        raise ValueError("실험을 만들 때 적은 가설은 바꿀 수 없습니다. 달라진 생각은 '예상과 달랐던 점'에 적으세요.")
    if _pre_locked(note, exp) and any(new[f] != old[f] for f in PRE_FIELDS):
        raise ValueError("실행 전에 적은 가설·예상 결과·반증 기준은 실행 뒤 바꿀 수 없습니다. "
                         "달라진 생각은 '예상과 달랐던 점'에 적으세요.")


def _resolve_evidence(conn: sqlite3.Connection, exp: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    summary = exp.get("summary") or {}
    for item in items:
        item = {**item, "ref": item["ref"].strip(), "value": None, "question": None, "trace_id": None, "attempt": None}
        if item["kind"] in ("run", "trace"):
            column = "run_id" if item["kind"] == "run" else "trace_id"
            row = conn.execute(f"SELECT run_id, trace_id, question, experiment_attempt FROM runs "
                               f"WHERE {column}=? AND experiment_id=? LIMIT 1", (item["ref"], exp["experiment_id"])).fetchone()
            if row is None:
                raise ValueError(f"근거 {item['ref'] or '(빈 값)'}: 이 실험의 실행 기록이 아닙니다.")
            item.update(question=row["question"], trace_id=row["trace_id"], attempt=row["experiment_attempt"])
        elif item["kind"] == "metric":
            value = summary.get(item["ref"])
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"근거 지표 {item['ref'] or '(빈 값)'}: 이 실험의 자동 평가 요약에 없는 지표입니다.")
            item.update(value=float(value), attempt=exp["active_attempt"])
        elif not (item["ref"] or item["note"].strip()):
            raise ValueError("근거: 검색 결과·기타 근거는 내용을 적으세요.")
        out.append(item)
    return out


def _check_next(conn: sqlite3.Connection, exp_id: str, next_id: str) -> None:
    if not next_id:
        return
    if next_id == exp_id:
        raise ValueError("다음 실험으로 자기 자신을 고를 수 없습니다.")
    if conn.execute("SELECT 1 FROM experiments WHERE experiment_id=?", (next_id,)).fetchone() is None:
        raise ValueError("다음 실험으로 고른 실험을 찾을 수 없습니다.")


def _write(conn: sqlite3.Connection, exp: dict[str, Any], note: dict[str, Any] | None, content: dict[str, Any],
           author: str, request_id: str) -> None:
    now = utcnow().isoformat()
    pre_written = any(content[f].strip() for f in PRE_FIELDS)
    pre_at = note["pre_recorded_at"] if note and note["pre_recorded_at"] else (now if pre_written else None)
    pre_status = note["pre_recorded_status"] if note and note["pre_recorded_at"] else (exp["status"] if pre_written else None)
    body = db.dumps(content)
    if note is None:
        note_id, revision = new_id("note"), 1
        try:
            conn.execute(
                "INSERT INTO experiment_notes (note_id, experiment_id, revision, created_at, created_by, updated_at,"
                " updated_by, experiment_attempt, pre_recorded_at, pre_recorded_status, verdict, decision, content,"
                " last_request_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (note_id, exp["experiment_id"], revision, now, author, now, author, exp["active_attempt"], pre_at,
                 pre_status, content["verdict"], content["decision"], body, request_id or None))
        except sqlite3.IntegrityError as exc:  # 다른 요청이 먼저 만들었다
            raise NoteConflict("다른 사람이 먼저 이 실험의 기록을 만들었습니다.",
                               _public(_note_row(conn, exp["experiment_id"]))) from exc
    else:
        note_id, revision = note["note_id"], note["revision"] + 1
        updated = conn.execute(
            "UPDATE experiment_notes SET revision=?, updated_at=?, updated_by=?, experiment_attempt=?, pre_recorded_at=?,"
            " pre_recorded_status=?, verdict=?, decision=?, content=?, last_request_id=? WHERE note_id=? AND revision=?",
            (revision, now, author, exp["active_attempt"], pre_at, pre_status, content["verdict"], content["decision"],
             body, request_id or None, note_id, note["revision"]))
        if updated.rowcount != 1:
            raise NoteConflict("다른 사람이 먼저 저장했습니다.", _public(_note_row(conn, exp["experiment_id"])))
    conn.execute("INSERT INTO experiment_note_revisions (note_id, revision, saved_at, saved_by, experiment_attempt, content)"
                 " VALUES (?,?,?,?,?,?)", (note_id, revision, now, author, exp["active_attempt"], body))


def save_note(exp_id: str, req: SaveNote, actor: str) -> dict[str, Any]:
    """기록을 만들거나 고친다. actor: 로그인 계정(없으면 요청에 적은 이름)."""
    author = actor.strip()
    if not author:
        raise ValueError("작성자 이름을 입력하세요.")
    content = req.model_dump(exclude={"base_revision", "request_id", "author"})
    with db.transaction() as conn:
        exp = _experiment(conn, exp_id)
        note = _note_row(conn, exp_id)
        if note and req.request_id and note["last_request_id"] == req.request_id:
            return get_note(exp_id)  # 이미 반영된 같은 요청
        if req.base_revision != (note["revision"] if note else 0):
            raise NoteConflict("편집하는 사이 다른 사람이 이 기록을 저장했습니다.", _public(note))
        old = note["content"] if note else NoteContent().model_dump()
        _check_pre(exp, note, content, old)
        content["evidence"] = _resolve_evidence(conn, exp, content["evidence"])
        _check_next(conn, exp_id, content["next_experiment_id"])
        _write(conn, exp, note, content, author, req.request_id)
    return get_note(exp_id)


def record_before_run(conn: sqlite3.Connection, exp_id: str, author: str, *, expected_result: str = "",
                      falsification_criteria: str = "") -> None:
    """실험을 만들 때 함께 적은 예상 결과·반증 기준 (실행 전 기록 → 실행 뒤 잠긴다)."""
    if not (expected_result.strip() or falsification_criteria.strip()):
        return
    content = NoteContent(expected_result=expected_result, falsification_criteria=falsification_criteria).model_dump()
    exp = _experiment(conn, exp_id)
    if _note_row(conn, exp_id) is None:
        _write(conn, exp, None, content, author or "unknown", "")


# ---------------------------------------------------------------------------
# A/B 비교
# ---------------------------------------------------------------------------
def _area(path: str) -> str:
    """설정 차이의 종류: model(임베딩·재순위·생성 모델) · index(파싱·청킹·색인) · retrieval(검색·후처리) · other."""
    head = path.split(".", 1)[0]
    if "embedder" in path or head == "generation" or path.endswith(".model") or ".model." in path:
        return "model"
    if head in ("parse", "chunking", "indexes"):
        return "index"
    if head in ("retrieval", "post", "query"):
        return "retrieval"
    return "other"


def compare(a_id: str, b_id: str) -> dict[str, Any]:
    """두 실험의 자동 결과·사람 기록과 비교 조건 차이. 조건이 다르면 지표를 그대로 견주면 안 된다는 근거가 된다."""
    from app.experiments.runner import diff_config

    if a_id == b_id:
        raise ValueError("서로 다른 두 실험을 고르세요.")
    conn = db.get_conn()
    exps = [_experiment(conn, a_id), _experiment(conn, b_id)]
    configs = [PipelineConfig.from_yaml_str(exp["config_yaml"]).model_dump() for exp in exps]
    differences = [{"area": _area(path), "path": path, "a": a, "b": b}
                   for path, (a, b) in diff_config(configs[0], configs[1]).items()]
    a, b = exps
    for key in ("dataset_name", "dataset_version"):
        if a[key] != b[key]:
            differences.insert(0, {"area": "dataset", "path": key, "a": a[key], "b": b[key]})
    if a["index_version"] != b["index_version"]:
        differences.append({"area": "index", "path": "index_version", "a": a["index_version"], "b": b["index_version"]})
    sides = []
    for exp in exps:
        note = _note_row(conn, exp["experiment_id"])
        sides.append({"experiment": _experiment_view(exp), "note": _public(note), "context": _context(conn, exp, note)})
    return {"a": sides[0], "b": sides[1], "differences": differences,
            "same_dataset": a["dataset_name"] == b["dataset_name"] and a["dataset_version"] == b["dataset_version"],
            "failure_codes": FAILURE_CODES}

import { creatorLabel } from "../../lib/format.js";
import { Field, FieldNote, Select, TextArea, TextInput } from "../../components/form.jsx";
/** 사람이 쓰는 실험 결과 기록 (가설·관찰·실패 원인·결정)과 두 실험의 기록 비교.
 *  자동 실행 결과(지표·Trace)는 읽기만 한다. 저장 전 내용은 이 브라우저에 임시 저장해 화면을 옮기거나 새로고침해도 남긴다. */
import { useEffect, useImperativeHandle, useReducer, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button, Empty, Status, Tag } from "../../components/ui.jsx";
import { api, useSession } from "../../lib/api.js";
import { fmtRatio, fmtTime } from "../../lib/format.js";
import { useAsync } from "../../lib/hooks.js";
import { changedFieldLines, indexLabel, statusLabel } from "../../lib/labels.js";
import { experimentNotes } from "../../lib/resources.js";
import { href } from "../../lib/router.js";
import { readStorage, writeStorage } from "../../lib/store.js";
import { ExperimentSelect } from "./ExperimentSelect.jsx";

export const VERDICTS = { "": "미판정", success: "성공", partial: "부분 성공", failure: "실패", inconclusive: "판단 불가 (근거 부족)" };
export const DECISIONS = { "": "미결정", adopt: "채택", reject: "기각", hold: "보류" };
const CAUSE_STATUS = { suspected: "추정", verified: "확인됨" };
const EVIDENCE_KINDS = { run: "실행·Trace", trace: "Trace", metric: "평가 지표", search: "검색 결과", other: "기타" };
const EMPTY = {
  hypothesis: "", expected_result: "", falsification_criteria: "", observed_result: "", unexpected: "", verdict: "",
  causes: [], evidence: [], decision: "", decision_rationale: "", next_plan: "", revalidate: null, next_experiment_id: "",
};
const AUTHOR_KEY = "rag-note-author";
const draftKey = (id) => `rag-exp-note-draft:${id}`;
const NOT_OFFICIAL = "F- 코드는 팀 내부 진단 분류이며 공식 대회 오류 코드가 아니에요.";
const NOT_SCORE = "Hit@5·MRR 등은 팀이 만든 평가셋에서 잰 검색 지표예요. 공식 대회 점수가 아니며, 이 값만으로 공식 점수가 올랐다고 판단할 수 없어요.";

const newRequestId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
/** 서버가 채우는 값은 빼고 비교·전송한다. */
const editable = (content) => ({ ...EMPTY, ...content,
  evidence: (content?.evidence || []).map(({ kind, ref, note }) => ({ kind, ref, note: note || "" })) });

/** 실패 단계 요약: 원인이 없으면 미확인, 추정만 있으면 그렇게 표시 */
function causeSummary(content, codes = {}) {
  const causes = content?.causes || [];
  if (!causes.length) return "미확인";
  const verified = causes.filter((c) => c.status === "verified");
  const label = (c) => `${c.code}${codes[c.code] ? ` ${codes[c.code]}` : ""}`;
  return [verified.length ? `확인됨: ${verified.map(label).join(", ")}` : "확인된 원인 없음 (미확인)",
    causes.some((c) => c.status !== "verified") && `추정: ${causes.filter((c) => c.status !== "verified").map(label).join(", ")}`]
    .filter(Boolean).join(" · ");
}

function NoteTextArea({ id, label, value, onChange, disabled, hint, rows = 2 }) {
  return <Field htmlFor={id} label={label} note={hint}><TextArea id={id} prose rows={rows} value={value} disabled={disabled} maxLength={20000}
      onChange={(e) => onChange(e.target.value)} />
  </Field>;
}

function Facts({ rows }) {
  return <dl className="facts">{rows.filter((row) => row && row[1] != null && row[1] !== "").map(([label, value, wide]) =>
    <div key={label} className={wide ? "fact-wide" : undefined}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

function BasicInfo({ experiment, context, note, indexes }) {
  const index = indexes.find((item) => item.index_version === experiment.index_version);
  const runs = context.run_count
    ? `${context.run_count}건${Object.keys(context.run_statuses).length > 1 || !context.run_statuses.ok
      ? ` (${Object.entries(context.run_statuses).map(([s, n]) => `${statusLabel(s)} ${n}`).join(", ")})` : ""}`
    : "아직 실행 기록이 없어요";
  const author = note ? `${creatorLabel(note.created_by)}${note.updated_by !== note.created_by ? ` (최근 수정 ${creatorLabel(note.updated_by)})` : ""}` : "기록 없음";
  // 상태·데이터셋 이름·바뀐 설정은 위 요약에 있으므로 여기서는 재현에 필요한 값만 접어 둔다
  return <>
    {experiment.error && <p className="notice">실행 오류: {experiment.error}</p>}
    <details className="note-basic">
      <summary className="small">실행 정보 <span className="faint">· {runs} · 작성자 {author}</span></summary>
      <Facts rows={[
        ["Experiment ID", <span className="mono small">{experiment.experiment_id}</span>],
        ["작성자", author],
        ["실행", runs],
        ["실행 일시", context.first_run_at ? `${fmtTime(context.first_run_at)} ~ ${fmtTime(context.last_run_at)}` : "-"],
        context.attempt && ["실행 시도", <span className="mono small" data-tip={`실행 시도 ${context.attempts}회`}>{context.attempt}</span>],
        ["데이터셋 버전", `${experiment.dataset_name || "-"} · ${experiment.dataset_version || "-"}`],
        ["인덱스 버전", experiment.index_version ? <span data-tip={experiment.index_version}>{index ? indexLabel(index, indexes) : experiment.index_version}</span> : "-"],
        ["설정 해시", <span className="mono small">{experiment.pipeline_config_hash}</span>],
      ]} />
    </details>
  </>;
}

function CauseEditor({ causes, codes, onChange, disabled }) {
  const set = (i, patch) => onChange(causes.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  return <div className="form-stack">
    {causes.map((cause, i) => <div key={i} className="note-item">
      <div className="inline-form">
        <Field label="분류"><Select value={cause.code} disabled={disabled} onChange={(e) => set(i, { code: e.target.value })}>
          {Object.entries(codes).map(([code, label]) => <option key={code} value={code}>{code} · {label}</option>)}
        </Select></Field>
        <Field label="확인 정도"><Select value={cause.status} disabled={disabled} onChange={(e) => set(i, { status: e.target.value })}>
          {Object.entries(CAUSE_STATUS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select></Field>
        <Button className="btn btn-quiet btn-sm" disabled={disabled} onClick={() => onChange(causes.filter((_, j) => j !== i))}>빼기</Button>
      </div>
      <TextArea prose rows={2} value={cause.detail} disabled={disabled} maxLength={20000}
        aria-label={`${cause.code} 내용`} placeholder={cause.status === "verified" ? "무엇으로 확인했는지 (필수)" : "왜 그렇게 추정하는지"}
        onChange={(e) => set(i, { detail: e.target.value })} />
    </div>)}
    {!causes.length && <p className="small faint">원인을 적지 않으면 실패 단계는 '미확인'으로 표시돼요.</p>}
    <div><Button className="btn btn-sm" disabled={disabled}
      onClick={() => onChange([...causes, { code: "F-RETR", status: "suspected", detail: "" }])}>원인 추가</Button></div>
    <FieldNote>{NOT_OFFICIAL} 추정은 '추정', 로그·Trace 로 확인했으면 '확인됨'으로 고르세요.</FieldNote>
  </div>;
}

function EvidenceEditor({ evidence, results, metrics, onChange, disabled, focusLast }) {
  const set = (i, patch) => onChange(evidence.map((e, j) => (j === i ? { ...e, ...patch } : e)));
  const add = (item) => { focusLast.current = true; onChange([...evidence, item]); };
  const runs = results.filter((row) => row.run_id);
  const last = useRef(null);
  // 근거를 새로 붙이면 (결과 표에서 붙인 것 포함) 바로 설명을 적을 수 있게 그 칸으로 옮긴다
  useEffect(() => {
    if (!focusLast.current) return;
    focusLast.current = false;
    last.current?.scrollIntoView({ block: "nearest" });
    last.current?.querySelector("textarea")?.focus({ preventScroll: true });
  }, [evidence.length, focusLast]);
  return <div className="form-stack">
    {evidence.map((item, i) => <div key={i} className="note-item" ref={i === evidence.length - 1 ? last : undefined}>
      <div className="inline-form">
        <Field label="종류"><Select value={item.kind} disabled={disabled} onChange={(e) => set(i, { kind: e.target.value, ref: "" })}>
          {Object.entries(EVIDENCE_KINDS).filter(([key]) => key !== "trace" || item.kind === "trace")
            .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select></Field>
        {item.kind === "run" && <Field label="실행" inline width="grow"><Select value={item.ref} disabled={disabled} onChange={(e) => set(i, { ref: e.target.value })}>
          <option value="">문항 고르기</option>
          {runs.map((row) => <option key={row.run_id} value={row.run_id}>{row.question_id} · {row.question}</option>)}
        </Select></Field>}
        {item.kind === "metric" && <Field label="지표" inline><Select value={item.ref} disabled={disabled} onChange={(e) => set(i, { ref: e.target.value })}>
          <option value="">지표 고르기</option>
          {metrics.map(([key, value]) => <option key={key} value={key}>{key} = {fmtRatio(value)}</option>)}
        </Select></Field>}
        {["search", "other", "trace"].includes(item.kind) && <Field label="참조" inline width="grow"><TextInput value={item.ref} disabled={disabled}
          maxLength={300} placeholder={item.kind === "search" ? "질문 ID·청크 ID·쪽 등" : "참조"} onChange={(e) => set(i, { ref: e.target.value })} /></Field>}
        <Button className="btn btn-quiet btn-sm" disabled={disabled} onClick={() => onChange(evidence.filter((_, j) => j !== i))}>빼기</Button>
      </div>
      <TextArea prose rows={2} value={item.note} disabled={disabled} maxLength={20000} aria-label="근거 설명"
        placeholder="이 근거에서 무엇을 봤는지" onChange={(e) => set(i, { note: e.target.value })} />
    </div>)}
    {evidenceHint(results, metrics)}
    <div className="actions">
      <Button className="btn btn-sm" disabled={disabled || !runs.length} onClick={() => add({ kind: "run", ref: "", note: "" })}>실행·Trace 근거</Button>
      <Button className="btn btn-sm" disabled={disabled || !metrics.length} onClick={() => add({ kind: "metric", ref: "", note: "" })}>지표 근거</Button>
      <Button className="btn btn-sm" disabled={disabled} onClick={() => add({ kind: "search", ref: "", note: "" })}>검색 결과·기타</Button>
    </div>
    {runs.length > 0 && <FieldNote>문항별 결과 표의 '근거로 추가'를 누르면 그 실행을 바로 근거로 붙일 수 있어요.</FieldNote>}
    <FieldNote>지표 값은 저장할 때 서버가 이 실험의 자동 평가 요약에서 그대로 옮겨 적어요.</FieldNote>
  </div>;
}

function evidenceHint(results, metrics) {
  if (results.length || metrics.length) return null;
  return <p className="small faint">자동 평가 결과가 없어 실행·지표 근거는 고를 수 없어요. 검색 결과·기타 근거는 적을 수 있어요.</p>;
}

/** 읽기 전용 보기 */
function NoteView({ note, experiment, codes }) {
  const c = note.content;
  const text = (value) => value?.trim() ? value : <span className="faint">-</span>;
  return <div className="form-stack">
    <h4 className="sub-label">실행 후 결과</h4>
    <Facts rows={[["판단", VERDICTS[c.verdict]], ["실패 단계", causeSummary(c, codes)],
      ["실제 관찰 결과", text(c.observed_result), true], ["예상과 달랐던 점", text(c.unexpected), true]]} />
    {c.causes.length > 0 && <ul className="rows compact">{c.causes.map((cause, i) => <li key={i} className="row no-rank"><div className="row-main">
      <div className="row-head"><span className="row-title">{cause.code} · {codes[cause.code] || ""}</span>
        <Tag className={cause.status === "verified" ? "tag-ok" : "tag-warn"}>{CAUSE_STATUS[cause.status]}</Tag></div>
      {cause.detail && <div className="row-meta pre">{cause.detail}</div>}</div></li>)}</ul>}
    {c.evidence.length > 0 && <><h4 className="sub-label">근거</h4><EvidenceList evidence={c.evidence} /></>}
    <h4 className="sub-label">의사결정</h4>
    <Facts rows={[["결정", DECISIONS[c.decision]],
      ["재검증", c.revalidate == null ? "미정" : c.revalidate ? "필요" : "불필요"],
      c.next_experiment_id && ["다음 실험", <a href={href("experiments", { exp: c.next_experiment_id, cmp: experiment.experiment_id })}>{c.next_experiment_id}</a>],
      ["판단 근거", text(c.decision_rationale), true], ["다음 개선 계획", text(c.next_plan), true]]} />
  </div>;
}

function EvidenceList({ evidence }) {
  return <ul className="rows compact">{evidence.map((item, i) => <li key={i} className="row no-rank"><div className="row-main">
    <div className="row-head"><span className="row-title">{EVIDENCE_KINDS[item.kind]} · {
      item.trace_id ? <a href={href("traces", { trace: item.trace_id, source: "all" })} data-tip={item.ref}>{item.question || item.ref}</a>
        : item.kind === "metric" ? `${item.ref} = ${fmtRatio(item.value)}` : item.ref}</span>
      {item.attempt && <span className="small faint mono" data-tip="근거를 고른 실행 시도">{item.attempt}</span>}</div>
    {item.note && <div className="row-meta pre">{item.note}</div>}</div></li>)}</ul>;
}

function PreThoughts({ experiment, context, note, content, update, editing }) {
  const locked = context.pre_locked;
  const afterRun = note?.pre_recorded_status && !["created", "queued"].includes(note.pre_recorded_status);
  const tag = note?.pre_recorded_at && <span className="small faint">{locked
    ? `실행 전 기록 (${fmtTime(note.pre_recorded_at)}) · 실행 후 수정 불가`
    : afterRun ? `실행 후 작성 (${fmtTime(note.pre_recorded_at)}, 당시 상태 ${statusLabel(note.pre_recorded_status)})`
      : `실행 전 기록 (${fmtTime(note.pre_recorded_at)})`}</span>;
  const own = context.hypothesis_source !== "experiment";
  const off = !editing || locked;
  return <div className="form-stack">
    <div className="block-head"><h4 className="sub-label">실험 전 사고 기록</h4>{tag}</div>
    <Facts rows={[["실험 목적", experiment.purpose || "-", true],
      !own && ["최초 가설 (실험 생성 때 기록 · 수정 불가)", experiment.hypothesis, true]]} />
    {own && (editing ? <NoteTextArea id="note-hypothesis" label="가설 (실험 생성 때 비어 있음)" value={content.hypothesis} disabled={off}
      onChange={(v) => update({ hypothesis: v })} rows={2}
      hint={experiment.status === "created" || experiment.status === "queued" ? null : "실행 후에 적는 가설은 '실행 후 작성'으로 표시돼요."} />
      : <Facts rows={[["가설", content.hypothesis || "-", true]]} />)}
    {editing ? <>
      <NoteTextArea id="note-expected" label="예상 결과" value={content.expected_result} disabled={off}
        onChange={(v) => update({ expected_result: v })} />
      <NoteTextArea id="note-falsification" label="가설이 틀렸다고 판단할 반증 기준" value={content.falsification_criteria} disabled={off}
        onChange={(v) => update({ falsification_criteria: v })} hint={locked ? "달라진 생각은 아래 '예상과 달랐던 점'에 적으세요." : null} />
    </> : <Facts rows={[["예상 결과", content.expected_result || "-", true], ["반증 기준", content.falsification_criteria || "-", true]]} />}
  </div>;
}

/**
 * 기록 초안 상태. draft 는 서버 기록과 다르게 고친 내용 {content, base_revision} (없으면 서버 기록 그대로).
 * phase: idle | saving | saved | failed | conflict
 * parked: 저장하지 않은 초안을 남겨 둔 채 편집을 닫았다 (복원한 초안도 처음에는 닫아 둔다).
 */
function noteReducer(state, action) {
  switch (action.type) {
    case "edit":
      return { ...state, draft: { content: { ...action.content, ...action.patch }, base_revision: action.base },
        editing: true, parked: false, phase: state.phase === "saving" ? "saving" : "idle" };
    case "editing":
      return { ...state, editing: action.editing, parked: action.editing ? false : state.parked };
    case "park":
      return { ...state, editing: false, parked: true };
    case "rebase":
      return { ...state, draft: { content: action.content, base_revision: action.base } };
    case "saving":
      return { ...state, editing: true, parked: false, phase: "saving", error: null };
    case "saved": {
      // 저장 요청 이후 바뀐 필드만 서버가 돌려준 최신 기록 위에 남긴다.
      const saved = editable(action.note.content);
      const latest = state.draft?.content ?? action.body;
      const edits = Object.fromEntries(Object.entries(latest).filter(([field, value]) => !same(value, action.body[field])));
      const next = { ...saved, ...edits };
      const unsaved = !same(next, saved);
      return { ...state, draft: unsaved ? { content: next, base_revision: action.note.revision } : null,
        phase: unsaved ? "idle" : "saved", error: null, conflict: null, restored: false };
    }
    case "failed":
      return { ...state, phase: "failed", error: action.error };
    case "conflict":
      return { ...state, phase: "conflict", error: action.error, conflict: action.current };
    case "takeServer":
      return { ...state, draft: null, phase: "idle", error: null, conflict: null, restored: false };
    case "discard":
      return { ...state, draft: null, phase: "idle", error: null, conflict: null, restored: false, editing: false, parked: false };
    default:
      return state;
  }
}

function initialNote(id) {
  const stored = readStorage(localStorage, draftKey(id), null);
  const draft = stored && { content: editable(stored.content), base_revision: stored.base_revision };
  return { draft, editing: false, parked: Boolean(draft), phase: "idle", error: null, conflict: null, restored: Boolean(draft) };
}

/**
 * 실험 기록 편집: 서버 기록(server)과 이 브라우저에 임시 저장한 초안을 맞춰 보여 주고, 저장·충돌 처리를 한다.
 * 초안이 서버 기록과 같으면 초안이 없는 것으로 본다.
 */
function useNoteDraft(id, server, { reload, setServer, onSaved }) {
  const session = useSession();
  const [state, dispatch] = useReducer(noteReducer, id, initialNote);
  const [author, setAuthor] = useState(() => { const saved = readStorage(localStorage, AUTHOR_KEY, ""); return saved.includes("@") ? creatorLabel(saved) : saved; });
  const request = useRef({ key: null, id: null, sending: false });
  const note = server?.note;
  const serverContent = editable(note?.content || EMPTY);
  const draft = server && state.draft && !same(state.draft.content, serverContent) ? state.draft : null;
  const content = draft?.content ?? serverContent;
  const base = draft?.base_revision ?? (note?.revision || 0);
  const dirty = Boolean(draft);

  // 고친 내용은 이 브라우저에 남겨, 화면을 옮기거나 새로고침해도 이어서 쓸 수 있게 한다
  useEffect(() => {
    if (server) writeStorage(localStorage, draftKey(id), draft && { ...draft, saved_at: new Date().toISOString() });
  }, [id, server, draft]);

  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function save(baseRevision = base, body = content) {
    if (request.current.sending) return;  // 연속 클릭
    const login = session.google_user;
    if (!login && !author.trim()) {
      dispatch({ type: "failed", error: new Error("작성자 이름을 입력하세요.") });
      return;
    }
    const key = JSON.stringify([baseRevision, body, author]);
    if (request.current.key !== key) request.current = { key, id: newRequestId() };  // 같은 내용 재시도는 같은 요청 ID
    request.current.sending = true;
    dispatch({ type: "saving" });
    try {
      const result = await api(`/experiments/${encodeURIComponent(id)}/note`, { method: "PUT",
        body: { ...body, base_revision: baseRevision, request_id: request.current.id, author: login ? "" : author.trim() } });
      if (!login) writeStorage(localStorage, AUTHOR_KEY, author.trim());
      request.current = { key: null, id: null, sending: false };
      // 저장 응답이 최신 기록 전체이므로 바로 반영한다 (다시 불러오는 동안 이전 기록이 보이면 그 위에 고쳐 쓰게 된다)
      setServer(result);
      dispatch({ type: "saved", note: result.note, body });
      experimentNotes.reload();
      onSaved?.();
    } catch (err) {
      request.current.sending = false;
      dispatch(err.status === 409 && Object.hasOwn(err, "current")
        ? { type: "conflict", error: err, current: err.current } : { type: "failed", error: err });
    }
  }

  function takeServer() {
    // 충돌 응답에 실린 서버 기록을 먼저 보여 주고, 맥락(실행 정보)은 다시 불러온다
    if (state.phase === "conflict") {
      setServer((data) => data && (data.note?.revision ?? 0) <= (state.conflict?.revision ?? 0) ? { ...data, note: state.conflict } : data);
    }
    dispatch({ type: "takeServer" });
    reload();
  }

  return {
    ...state, editing: state.editing || (dirty && !state.parked), restored: state.restored && dirty, parked: state.parked && dirty,
    note, content, dirty, author, setAuthor, save, takeServer,
    setEditing: (editing) => dispatch({ type: "editing", editing }),
    park: () => dispatch({ type: "park" }),
    update: (patch) => dispatch({ type: "edit", content, base, patch }),
    discard: () => dispatch({ type: "discard" }),
    /** 충돌 화면에서 '내 내용으로 다시 저장': 서버의 최신 revision 을 기준으로 삼는다 (이후 재시도도 이 기준). */
    keepMine() {
      // 서버에 기록이 없어졌으면(current 가 null) 새 기록으로(revision 0) 다시 저장한다. 내 초안을 버리지 않는다.
      const revision = state.conflict?.revision ?? 0;
      dispatch({ type: "rebase", content, base: revision });
      save(revision, content);
    },
  };
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const SAVE_KEY_HINT = isMac ? "⌘S" : "Ctrl+S";

/**
 * 실험 상세 화면의 '결과 기록' 블록.
 * dockable 이면 편집 폼을 dock (화면 옆 고정 패널) 안에 그려, 문항별 결과를 보면서 쓸 수 있게 한다.
 * dock 이 붙기 전에는 폼을 그리지 않는다 (상세 화면에 잠깐 그렸다가 옮기면 포커스를 잃는다).
 * onStatus 로 편집 여부와 근거로 붙인 실행 목록을 알리고, handle 로 결과 표에서 근거를 붙일 수 있게 한다.
 */
export function ExperimentNote({ revision=0, experiment, results, list, indexes, onSaved, dockable = false, dock = null, onStatus, handle,
  visible = true, onSettled, request }) {
  const id = experiment.experiment_id;
  const session = useSession();
  // 실험 상태가 바뀌거나 저장 뒤 다시 불러오는 동안에도 이전 기록을 그대로 둔다 (폼이 사라졌다 나타나며 화면이 튀지 않게)
  const ownRequest = useAsync((signal) => api(`/experiments/${encodeURIComponent(id)}/note`, { signal }),
    [id, experiment.status, experiment.active_attempt,revision],{enabled:!request});
  const loaded=request || ownRequest;
  const server = loaded.data?.experiment?.experiment_id === id ? loaded.data : null;
  const settled=Boolean(server || loaded.error);
  useEffect(() => { onSettled?.(settled); }, [onSettled,settled]);
  const { note, content, dirty, editing, parked, phase, error, conflict, restored, author, setAuthor, setEditing, park, update, save,
    discard, keepMine, takeServer } = useNoteDraft(id, server, { reload: loaded.reload, setServer: loaded.set, onSaved });
  const focusEvidence = useRef(false);
  const focusOnOpen = useRef(false);
  const form = useRef(null);
  const editButton = useRef(null);
  const wasEditing = useRef(editing);
  const shortcut = useRef(null);
  const active = Boolean(server) && editing;
  const waiting = dockable && !dock;

  const evidenceRuns = content.evidence.filter((item) => item.kind === "run" && item.ref).map((item) => item.ref);
  const runsKey = evidenceRuns.join("\n");
  useEffect(() => {
    onStatus?.({ editing: active, evidenceRuns: runsKey ? runsKey.split("\n") : [] });
  }, [onStatus, active, runsKey]);
  useEffect(() => () => onStatus?.({ editing: false, evidenceRuns: [] }), [onStatus]);

  useImperativeHandle(handle, () => ({
    addRunEvidence(runId) {
      if (!active || !runId) return;
      if (!content.evidence.some((item) => item.kind === "run" && item.ref === runId)) {
        focusEvidence.current = true;
        update({ evidence: [...content.evidence, { kind: "run", ref: runId, note: "" }] });
      }
    },
  }), [active, content.evidence, update]);

  // '기록 작성'으로 열면 첫 입력 칸으로 바로 옮긴다 (편집 패널이 붙은 뒤)
  useEffect(() => {
    if (!active || waiting || !focusOnOpen.current) return;
    focusOnOpen.current = false;
    form.current?.querySelector("textarea:not(:disabled), select:not(:disabled)")?.focus({ preventScroll: true });
    form.current?.scrollIntoView({ block: "nearest" });
  }, [active, waiting]);

  // 편집을 닫아 폼이 사라지면 포커스가 문서 맨 앞으로 가지 않게 '기록 수정' 버튼으로 돌려 둔다
  useEffect(() => {
    const closed = wasEditing.current && !editing;
    wasEditing.current = editing;
    if (closed && (!document.activeElement || document.activeElement === document.body)) editButton.current?.focus();
  }, [editing]);

  // 편집 중에는 화면 어디서든 Ctrl/⌘+S 로 기록을 저장한다 (결과 표를 보다가 눌러도 브라우저 '페이지 저장'이 뜨지 않게).
  // 한글 조합 중에는 e.key 가 "Process" 이므로 자판 위치(e.code)로 본다.
  // 다른 화면으로 옮기면 이 화면은 숨긴 채 남아 있으므로, 보이는 동안만 단축키를 받는다
  useEffect(() => {
    if (!active || !visible) return undefined;
    const onKey = (e) => shortcut.current?.(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, visible]);

  if (loaded.error && !server) return <section id="exp-note" className="block">
    <div className="block-head"><h3>결과 기록</h3></div>
    <div className="actions"><Status error={loaded.error} /><Button className="btn btn-quiet btn-sm" onClick={loaded.reload}>다시 시도</Button></div>
  </section>;
  if (!server) return <section id="exp-note" className="block" aria-busy="true">
    <div className="block-head"><h3>결과 기록</h3></div><Status loading>기록을 불러오는 중이에요.</Status></section>;

  const { context, failure_codes: codes } = server;
  const metrics = Object.entries(experiment.summary || {}).filter(([, v]) => typeof v === "number");
  const stateLabel = phase === "saving" ? "저장 중…" : phase === "failed" ? "저장 실패" : phase === "conflict" ? "저장 충돌"
    : editing ? (dirty ? "작성 중 (저장 안 됨)" : phase === "saved" ? `저장 완료 · ${fmtTime(note?.updated_at)}` : "편집 중")
      : parked ? "저장 안 된 초안 있음"
        : note ? `읽기 전용 · ${fmtTime(note.updated_at)} 수정 (${note.revision}번째 저장)` : "기록 없음";
  const stateClass = phase === "failed" || phase === "conflict" ? "tag-err" : phase === "saved" && !dirty ? "tag-ok" : "tag-warn";
  const canSave = (dirty || phase === "failed") && phase !== "saving";

  shortcut.current = (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.defaultPrevented) return;
    // 대화상자(복제·비교 실험 등)가 떠 있으면 그 안의 입력이므로 기록을 저장하지 않는다
    if (e.target instanceof Element && e.target.closest('dialog, [role="dialog"]')) return;
    // 자판 위치(e.code)는 한글 조합 중일 때만 본다. 늘 쓰면 Dvorak 등에서 Ctrl+O 같은 다른 키를 가로챈다.
    const composing = e.isComposing || e.key === "Process";
    const saveKey = ["s", "S", "ㄴ"].includes(e.key) || (composing && e.code === "KeyS");
    const submitKey = e.key === "Enter" && Boolean(form.current?.contains(e.target));
    if (!saveKey && !submitKey) return;
    e.preventDefault();
    // 충돌 중에는 아래에서 내 내용·서버 내용 중 하나를 골라야 한다 (같은 기준으로 다시 보내면 또 충돌한다)
    if (canSave && phase !== "conflict") save();
  };

  const editor = <form id="exp-note-form" ref={form} className={`note-form${dock ? " docked" : ""}`} aria-labelledby="exp-note-form-title"
    onSubmit={(e) => { e.preventDefault(); if (canSave) save(); }}>
    <div className="note-form-head">
      <h3 id="exp-note-form-title">결과 기록 작성</h3>
      <span className="small faint" data-tip={experiment.experiment_id}>{experiment.name}</span>
    </div>
    <div className="note-form-body form-stack">
      <PreThoughts experiment={experiment} context={context} note={note} content={content} update={update} editing />
      <h4 className="sub-label">실험 후 결과 기록</h4>
      <NoteTextArea id="note-observed" label="실제 관찰 결과" value={content.observed_result} rows={3} onChange={(v) => update({ observed_result: v })} />
      <NoteTextArea id="note-unexpected" label="예상과 달랐던 점" value={content.unexpected} onChange={(v) => update({ unexpected: v })} />
      <Field label="성공·실패 판단" inline><Select id="note-verdict" value={content.verdict} onChange={(e) => update({ verdict: e.target.value })}>
        {Object.entries(VERDICTS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </Select></Field>
      <h4 className="sub-label">실패 단계·원인 <span className="small faint">({causeSummary(content, codes)})</span></h4>
      <CauseEditor causes={content.causes} codes={codes} onChange={(causes) => update({ causes })} />
      <h4 className="sub-label">근거 (Trace·검색 결과·평가 지표)</h4>
      <EvidenceEditor evidence={content.evidence} results={results} metrics={metrics} focusLast={focusEvidence}
        onChange={(evidence) => update({ evidence })} />
      <h4 className="sub-label">의사결정</h4>
      <div className="inline-form">
        <Field label="결정"><Select id="note-decision" value={content.decision} onChange={(e) => update({ decision: e.target.value })}>
          {Object.entries(DECISIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select></Field>
        <Field label="재검증"><Select id="note-revalidate" value={content.revalidate == null ? "" : String(content.revalidate)}
          onChange={(e) => update({ revalidate: e.target.value === "" ? null : e.target.value === "true" })}>
          <option value="">미정</option><option value="true">필요</option><option value="false">불필요</option>
        </Select></Field>
        <ExperimentSelect id="note-next" label="다음 실험" value={content.next_experiment_id} grow
          onChange={(value) => update({ next_experiment_id: value })} list={list} base={experiment} />
      </div>
      <NoteTextArea id="note-rationale" label="판단 근거" value={content.decision_rationale} onChange={(v) => update({ decision_rationale: v })} />
      <NoteTextArea id="note-next-plan" label="다음 개선 계획 (다음 실험으로 이어진 이유)" value={content.next_plan} onChange={(v) => update({ next_plan: v })} />

      {!session.google_user && <Field label="작성자" inline><TextInput id="note-author" value={author} maxLength={300}
        onChange={(e) => setAuthor(e.target.value)} placeholder="이름" /></Field>}
      {session.google_user && <p className="small faint">작성자: {creatorLabel(session.google_user)}</p>}

      {phase === "conflict" && <div className="notice" role="alert">
        <p>{error?.message} {conflict ? `(${creatorLabel(conflict.updated_by)} · ${fmtTime(conflict.updated_at)} · ${conflict.revision}번째 저장)` : ""}</p>
        <p className="small">내가 쓴 내용은 이 화면과 이 브라우저 임시 저장에 그대로 있어요. 서버 내용을 확인한 뒤 고르세요.</p>
        {conflict && <ConflictDiff mine={content} theirs={editable(conflict.content)} />}
        <div className="actions">
          <Button className="btn btn-sm" onClick={keepMine}>내 내용으로 다시 저장</Button>
          <Button className="btn btn-quiet btn-sm" onClick={takeServer}>서버 내용으로 바꾸기 (내 초안 버림)</Button>
        </div>
      </div>}
    </div>
    {/* 폼이 길어도 저장 버튼과 상태는 항상 보이게 아래에 붙여 둔다 */}
    <div className="note-form-foot">
      {phase === "failed" && <div className="actions" role="alert"><Status error={error} />
        <span className="small faint">작성한 내용은 이 브라우저에 임시 저장되어 있어요.</span></div>}
      {phase === "conflict" && <p className="small" role="status">저장 충돌: 위에서 서버 내용과 비교한 뒤 고르세요.</p>}
      <div className="actions">
        <Button id="exp-note-save" type="submit" className="btn btn-primary" busy={phase === "saving"} disabled={!dirty && phase !== "failed"}
          aria-keyshortcuts={isMac ? "Meta+S" : "Control+S"}>
          {phase === "failed" ? "다시 저장" : "저장"}</Button>
        <Button className="btn btn-quiet" disabled={phase === "saving"} onClick={() => (dirty ? discard() : setEditing(false))}>
          {dirty ? "변경 취소" : "닫기"}</Button>
        {dirty && <Button className="btn btn-quiet" disabled={phase === "saving"} onClick={park}
          data-tip="저장하지 않은 내용은 이 브라우저에 남겨 두고 편집 패널만 닫아요">초안 두고 닫기</Button>}
        <span className="small faint note-form-state">{stateLabel} · {SAVE_KEY_HINT} 저장</span>
      </div>
    </div>
  </form>;

  return <section id="exp-note" className="block" aria-labelledby="exp-note-title">
    <div className="block-head">
      <h3 id="exp-note-title">결과 기록</h3>
      <div className="actions">
        <Tag id="exp-note-state" className={stateClass} role="status">{stateLabel}</Tag>
        {!editing && <Button id="exp-note-edit" ref={editButton} className="btn btn-sm" onClick={() => { focusOnOpen.current = true; setEditing(true); }}>
          {parked ? "초안 이어서 쓰기" : note ? "기록 수정" : "기록 작성"}</Button>}
      </div>
    </div>
    <p className="small faint">자동 실행 결과와 따로 저장되는 사람의 해석 기록이에요. 저장할 때마다 이전 내용이 기록 이력에 남아요.</p>
    <BasicInfo experiment={experiment} context={context} note={note} indexes={indexes} />
    {!context.run_count && <p className="notice">아직 실행 기록이 없어요. 실행 전 생각(예상 결과·반증 기준)을 먼저 적어 두면 실행 뒤에 잠겨 사후에 바뀌지 않아요.</p>}
    {experiment.status === "failed" && !context.has_metrics && <p className="notice">실행이 실패해 자동 평가 지표가 없어요. 실패 원인과 근거를 직접 기록할 수 있어요.</p>}
    {context.stale && <p className="notice">이 기록을 저장한 뒤 실험이 다시 실행됐어요. 근거의 실행 시도가 지금 결과와 다를 수 있어요.</p>}
    {restored && <p className="notice">저장하지 않은 초안을 이 브라우저에서 복원했어요.{editing ? "" : " '초안 이어서 쓰기'로 계속 쓸 수 있어요."}
      {" "}<Button className="btn btn-quiet btn-sm" onClick={discard}>초안 버리기</Button></p>}
    {parked && !restored && <p className="notice">저장하지 않은 초안이 있어요. 아래 기록은 마지막으로 저장한 내용이에요.
      {" "}<Button className="btn btn-quiet btn-sm" onClick={discard}>초안 버리기</Button></p>}

    {!editing && <PreThoughts experiment={experiment} context={context} note={note} content={content} update={update} editing={false} />}
    {!editing && (note ? <NoteView note={note} experiment={experiment} codes={codes} />
      : <Empty>아직 결과 기록이 없어요. '기록 작성'을 눌러 관찰 결과와 판단을 남기세요.</Empty>)}

    {editing && (dockable ? dock && <>
      <p className="small faint">오른쪽 편집 패널에서 작성 중이에요. 아래 문항별 결과의 '근거로 추가'로 실행을 근거에 붙일 수 있어요.</p>
      {createPortal(editor, dock)}
    </> : editor)}
    <NoteHistory id={id} revision={note?.revision} />
  </section>;
}

const FIELD_LABELS = {
  hypothesis: "가설", expected_result: "예상 결과", falsification_criteria: "반증 기준", observed_result: "관찰 결과",
  unexpected: "예상과 달랐던 점", verdict: "판단", causes: "실패 원인", evidence: "근거", decision: "결정",
  decision_rationale: "판단 근거", next_plan: "다음 계획", revalidate: "재검증", next_experiment_id: "다음 실험",
};

function ConflictDiff({ mine, theirs }) {
  const fields = Object.keys(FIELD_LABELS).filter((key) => !same(mine[key], theirs[key]));
  if (!fields.length) return <p className="small">내용은 같고 저장 순서만 달라요.</p>;
  const show = (v) => (typeof v === "string" ? v || "(비어 있음)" : JSON.stringify(v));
  return <div className="table-wrap"><table className="data-table">
    <thead><tr><th>항목</th><th>서버 (다른 사람)</th><th>내 내용</th></tr></thead>
    <tbody>{fields.map((key) => <tr key={key}><td>{FIELD_LABELS[key]}</td>
      <td className="pre">{show(theirs[key])}</td><td className="pre">{show(mine[key])}</td></tr>)}</tbody>
  </table></div>;
}

function NoteHistory({ id, revision }) {
  const [open, setOpen] = useState(false);
  const history = useAsync((signal) => api(`/experiments/${encodeURIComponent(id)}/note/revisions`, { signal }),
    [id, revision], { enabled: open && Boolean(revision) });
  if (!revision) return null;
  return <details className="note-history" onToggle={(e) => setOpen(e.currentTarget.open)}>
    <summary className="small">저장 이력 ({revision}회)</summary>
    <Status error={history.error} loading={history.loading}>{history.loading && "불러오는 중"}</Status>
    <ol className="rows compact">{(history.data || []).map((rev) => <li key={rev.revision} className="row no-rank"><div className="row-main">
      <div className="row-head"><span className="row-title">{rev.revision}번째 · {creatorLabel(rev.saved_by)}</span>
        <span className="small faint">{fmtTime(rev.saved_at)}</span></div>
      <div className="row-meta">{VERDICTS[rev.content.verdict]} · {DECISIONS[rev.content.decision]} · {causeSummary(rev.content)}</div>
      {rev.content.observed_result && <div className="row-meta pre">{rev.content.observed_result}</div>}
    </div></li>)}</ol>
  </details>;
}

// ---------------------------------------------------------------------------
// A/B 기록 비교
// ---------------------------------------------------------------------------
const AREAS = { dataset: "평가셋", index: "인덱스 (파싱·청킹·색인)", model: "모델 (임베딩·재순위·생성)", retrieval: "검색 설정", other: "기타 설정" };
const METRIC_GROUPS = [
  ["검색", [["hit@5", "Hit@5"], ["mrr@10", "MRR@10"], ["recall@5", "Recall@5"], ["ndcg@5", "nDCG@5"]]],
  ["생성", [["answer_accuracy", "답변 정확도 (사람 판정)"]]],
  ["근거", [["citation_valid_rate", "인용 유효율"], ["unsupported_answer_rate", "근거 없는 답변"]]],
];

function diffLines(differences) {
  const groups = {};
  for (const d of differences) (groups[d.area] ||= {})[d.path] = [d.a, d.b];
  return Object.entries(AREAS).filter(([area]) => groups[area])
    .map(([area, label]) => [label, changedFieldLines(groups[area])]);
}

export function NoteComparison({ aId, bId, version, onSettled }) {
  const result = useAsync((signal) => api(`/experiments/${encodeURIComponent(aId)}/compare/${encodeURIComponent(bId)}`, { signal }),
    [aId, bId, version]);
  // 기록을 저장해 다시 불러오는 동안에도 이전 비교를 그대로 둬 아래 화면이 밀리지 않게 한다
  const data = result.data?.a?.experiment?.experiment_id === aId && result.data?.b?.experiment?.experiment_id === bId ? result.data : null;
  const settled=Boolean(data || result.error);
  useEffect(() => { onSettled?.(settled); }, [onSettled,settled]);
  if (result.error && !data) return <section id="exp-note-compare" className="block"><h3>실험 기록 비교</h3>
    <div className="actions"><Status error={result.error} /><Button className="btn btn-quiet btn-sm" onClick={result.reload}>다시 시도</Button></div></section>;
  if (!data) return <section id="exp-note-compare" className="block" aria-busy="true"><h3>실험 기록 비교</h3><Status loading>불러오는 중</Status></section>;
  const sides = [data.a, data.b];
  const codes = data.failure_codes;
  const content = (side) => side.note?.content || EMPTY;
  const hypothesis = (side) => side.experiment.hypothesis || (content(side).hypothesis ? `${content(side).hypothesis} (기록에 보탠 가설)` : "-");
  const metric = (side, key) => { const v = side.experiment.summary?.[key]; return typeof v === "number" ? fmtRatio(v) : "-"; };
  const rows = [
    ["상태", (s) => statusLabel(s.experiment.status)],
    ["목적", (s) => s.experiment.purpose || "-"],
    ["가설", hypothesis],
    ["예상 결과", (s) => content(s).expected_result || "-"],
    ["반증 기준", (s) => content(s).falsification_criteria || "-"],
    ["기준 실험 대비 바뀐 설정", (s) => changedFieldLines(s.experiment.changed_fields).join("\n") || "-"],
    ["실제 관찰 결과", (s) => content(s).observed_result || "-"],
    ["예상과 달랐던 점", (s) => content(s).unexpected || "-"],
    ...METRIC_GROUPS.flatMap(([group, items]) => items.map(([key, label]) => [`${group} · ${label}`, (s) => metric(s, key), true])),
    ["판단", (s) => VERDICTS[content(s).verdict]],
    ["실패 원인", (s) => causeSummary(content(s), codes)],
    ["결정", (s) => DECISIONS[content(s).decision]],
    ["판단 근거", (s) => content(s).decision_rationale || "-"],
    ["다음 실험으로 이어진 이유", (s) => [content(s).next_experiment_id && `→ ${content(s).next_experiment_id}`, content(s).next_plan].filter(Boolean).join("\n") || "-"],
    ["기록 작성", (s) => (s.note ? `${creatorLabel(s.note.updated_by)} · ${fmtTime(s.note.updated_at)}` : "기록 없음")],
  ];
  const lines = diffLines(data.differences);
  return <section id="exp-note-compare" className="block">
    <div className="block-head"><h3>실험 기록 비교</h3><span className="small faint">A {sides[0].experiment.name} · B {sides[1].experiment.name}</span></div>
    {result.error && <div className="actions"><Status error={result.error} /><span className="small faint">아래는 마지막으로 불러온 비교예요.</span>
      <Button className="btn btn-quiet btn-sm" onClick={result.reload}>다시 시도</Button></div>}
    {lines.length > 0 ? <div className="notice"><strong>비교 조건이 달라요.</strong> 아래 차이가 결과에 함께 섞여 있어요.
      <dl className="facts note-diff">{lines.map(([label, items]) => <div key={label} className="fact-wide"><dt>{label}</dt><dd>{items.join("\n")}</dd></div>)}</dl>
    </div> : <p className="small faint">두 실험의 평가셋·인덱스·설정이 같아요.</p>}
    {!data.same_dataset && <p className="notice">평가셋이 달라 지표 값을 직접 견줄 수 없어요.</p>}
    <p className="notice">{NOT_SCORE}</p>
    <div className="table-wrap"><table className="data-table note-compare-table">
      <thead><tr><th>항목</th><th>A · {sides[0].experiment.name}</th><th>B · {sides[1].experiment.name}</th></tr></thead>
      <tbody>{rows.map(([label, value, num]) => <tr key={label}><th scope="row">{label}</th>
        {sides.map((side, i) => <td key={i} className={num ? "num" : "pre"}>{value(side)}</td>)}</tr>)}</tbody>
    </table></div>
  </section>;
}

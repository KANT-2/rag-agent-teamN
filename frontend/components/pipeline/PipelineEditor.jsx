/**
 * 파이프라인 단계 편집기.
 *
 * 설정은 고정 골격(파싱 → 청킹 계층 → 인덱스 → 질문 처리 → 검색 단계 → 후처리 → 문맥 → 프롬프트 → 생성 → 검증)이고,
 * 칸마다 서버에 등록된 연산자를 골라 쌓는다. 화면은 조합·순서·값만 바꾼다 (기법 코드는 app/operators/*.py).
 * 편집할 때마다 /api/config/resolve 로 검사해 어디가 왜 틀렸는지, 쓸 인덱스가 있는지 알려 준다.
 * 구조를 바꿨을 때(연산자 추가·교체 등)는 서버가 채운 기본값을 화면에 받아 온다.
 */
import { useEffect, useId, useRef, useState } from "react";

import { api } from "../../lib/api.js";
import { operators, presets as presetList } from "../../lib/resources.js";
import {
  NAME_PATTERN, PARTS, flowSummary, newStep, openaiModelKind, operatorIndex, partSummary, schemaDefaults, uniqueName,
} from "../../lib/pipeline.js";
import { MODE_LABELS, PART_LABELS } from "../../lib/labels.js";
import { useReportInvalid } from "../../lib/validity.js";
import { Status } from "../ui.jsx";
import { ParamForm } from "./ParamForm.jsx";

function MoveButtons({ list, index, onMove }) {
  return (
    <span className="pe-move">
      <button type="button" className="btn btn-quiet btn-sm" aria-label="위로" disabled={index === 0}
              onClick={() => onMove(index, index - 1)}>↑</button>
      <button type="button" className="btn btn-quiet btn-sm" aria-label="아래로" disabled={index === list.length - 1}
              onClick={() => onMove(index, index + 1)}>↓</button>
    </span>
  );
}

const swap = (list, a, b) => { [list[a], list[b]] = [list[b], list[a]]; };

/** 연산자 고르기 + 파라미터. step 이 null 이면 '없음' (allowNone) */
function StepEditor({ ops, slot, step, onChange, refs, allowNone = false, noneLabel = "없음", lead = null, tail = null, onError }) {
  const id = useId();
  const info = step ? ops.info(slot, step.op) : null;
  return (
    <div className="pe-step-body">
      <div className="pe-op-row">
        {lead}
        <label htmlFor={id} className="sr-only">{ops.slotLabel(slot)} 연산자</label>
        <select id={id} className="pe-op" value={step?.op || ""}
                onChange={(e) => onChange(newStep(ops, slot, e.target.value), true)}>
          {allowNone && <option value="">{noneLabel}</option>}
          {ops.forSlot(slot).map((o) => <option key={o.name} value={o.name}>{o.label}</option>)}
        </select>
        {info?.cache && <span className="tag" data-tip={`캐시 정책: ${info.cache}`}>캐시됨</span>}
        {tail}
      </div>
      {info?.description && <p className="field-note pe-desc">{info.description}</p>}
      {step && info && (
        <ParamForm schema={info.schema} params={step.params || {}} refs={refs} modelKind={openaiModelKind(slot, step.op)}
                   onError={onError} onChange={(params) => onChange({ ...step, params }, false)} />
      )}
    </div>
  );
}

/** 순서 있는 연산자 목록 (청킹 단계·질문 처리·후처리·검증·검색기) */
function StepList({ ops, slot, list, onChange, refs, min = 0, addLabel = "단계 추가", makeStep = null, onError }) {
  const addId = useId();
  const edit = (mutate, structural = true) => {
    const next = structuredClone(list);
    mutate(next);
    onChange(next, structural);
  };
  return (
    <div className="pe-list">
      <ol className="pe-steps">
        {list.map((step, i) => (
          <li key={i} className="pe-step">
            <StepEditor ops={ops} slot={slot} step={step} refs={refs} onError={onError}
                        onChange={(s, structural) => edit((next) => { next[i] = s; }, structural)}
                        lead={<span className="pe-step-no">{i + 1}</span>}
                        tail={(
                          <>
                            <span className="pe-spacer" />
                            <MoveButtons list={list} index={i} onMove={(a, b) => edit((next) => swap(next, a, b))} />
                            <button type="button" className="btn btn-quiet btn-sm" aria-label={`${i + 1}번째 단계 빼기`}
                                    disabled={list.length <= min} onClick={() => edit((next) => next.splice(i, 1))}>×</button>
                          </>
                        )} />
          </li>
        ))}
      </ol>
      <label htmlFor={addId} className="sr-only">{addLabel}</label>
      <select id={addId} className="pe-add" value=""
              onChange={(e) => e.target.value && edit((next) => next.push(makeStep ? makeStep(e.target.value) : newStep(ops, slot, e.target.value)))}>
        <option value="">＋ {addLabel}…</option>
        {ops.forSlot(slot).map((o) => <option key={o.name} value={o.name}>{o.label}</option>)}
      </select>
    </div>
  );
}

function NameInput({ value, label, onRename }) {
  const id = useId();
  const input = useRef(null);
  const [invalid, setInvalid] = useState(false);
  useReportInvalid(invalid, () => input.current?.reportValidity());
  return (
    <label htmlFor={id} className="pe-inline">{label}{" "}
      <input id={id} ref={input} type="text" className="mono pe-name" defaultValue={value} key={value} pattern={NAME_PATTERN} spellCheck={false}
             onChange={(e) => setInvalid(!e.target.validity.valid)}
             onBlur={(e) => { if (e.target.value.trim() !== value) onRename(e.target.value.trim()); }} />
    </label>
  );
}

function LevelsEditor({ ops, cfg, edit, refs, onError }) {
  const skipId = useId();
  const levels = cfg.chunking.levels;
  return (
    <>
      <div className="pe-card">
        <strong>문서 처리 정책</strong>
        <StepEditor ops={ops} slot="stream" step={cfg.chunking.stream || null} refs={refs}
                    allowNone noneLabel="기존 처리" onError={onError}
                    onChange={(step, structural) => edit((c) => {
                      if (step) c.chunking.stream = step;
                      else delete c.chunking.stream;
                    }, structural)} />
      </div>
      {!cfg.chunking.stream && (
        <label className="checkbox-label" htmlFor={skipId}>
          <input id={skipId} type="checkbox" checked={cfg.chunking.skip_front_matter !== false}
                 onChange={(e) => edit((c) => { c.chunking.skip_front_matter = e.target.checked; }, false)} />
          표지·목차 쪽 빼기
        </label>
      )}
      <ol className="pe-cards">
        {levels.map((lv, i) => (
          <li key={i} className="pe-card">
            <div className="pe-card-head">
              <strong>계층 {i + 1}</strong>
              <NameInput value={lv.name} label="이름" onRename={(now) => edit((c) => {
                const old = c.chunking.levels[i].name;
                c.chunking.levels[i].name = now;
                for (const o of c.chunking.levels) if (o.within === old) o.within = now;
                for (const ix of c.indexes) if (ix.level === old) ix.level = now;
              })} />
              <label className="pe-inline">자를 범위{" "}
                <select value={lv.within || ""} onChange={(e) => edit((c) => { c.chunking.levels[i].within = e.target.value || null; })}>
                  <option value="">문서 전체</option>
                  {levels.slice(0, i).map((p) => <option key={p.name} value={p.name}>{p.name} 안에서</option>)}
                </select>
              </label>
              <button type="button" className="btn btn-quiet btn-sm" disabled={levels.length <= 1} onClick={() => edit((c) => {
                const [gone] = c.chunking.levels.splice(i, 1);
                for (const o of c.chunking.levels) if (o.within === gone.name) o.within = gone.within;
                c.indexes = c.indexes.filter((ix) => ix.level !== gone.name);
                if (!c.indexes.length) {
                  c.indexes.push({ name: "chunk", level: c.chunking.levels.at(-1).name, represent: { op: "text", params: {} }, embedder: null });
                }
              })}>계층 빼기</button>
            </div>
            <StepList ops={ops} slot="chunk" list={lv.steps} min={1} addLabel="청킹 단계 추가" refs={refs} onError={onError}
                      onChange={(steps, structural) => edit((c) => { c.chunking.levels[i].steps = steps; }, structural)} />
          </li>
        ))}
      </ol>
      <button type="button" className="btn btn-quiet btn-sm" onClick={() => edit((c) => {
        const ls = c.chunking.levels;
        ls.push({ name: uniqueName(ls.map((l) => l.name), "child"), within: ls.at(-1).name,
          steps: [{ op: "recursive", params: { ...schemaDefaults(ops.info("chunk", "recursive")?.schema), size: 400, overlap: 80 } }] });
      })}>＋ 하위 계층 추가</button>
      <p className="field-note">하위 계층은 부모 청크 안에서만 자릅니다.</p>
    </>
  );
}

function IndexesEditor({ ops, cfg, edit, refs, onError }) {
  const levelNames = cfg.chunking.levels.map((l) => l.name);
  return (
    <>
      <ol className="pe-cards">
        {cfg.indexes.map((ix, i) => (
          <li key={i} className="pe-card">
            <div className="pe-card-head">
              <strong>인덱스 {i + 1}</strong>
              <NameInput value={ix.name} label="이름" onRename={(now) => edit((c) => {
                const old = c.indexes[i].name;
                c.indexes[i].name = now;
                for (const st of c.retrieval || []) for (const r of st.retrievers) if (r.params?.index === old) r.params.index = now;
              })} />
              <label className="pe-inline">색인할 계층{" "}
                <select value={ix.level} onChange={(e) => edit((c) => { c.indexes[i].level = e.target.value; })}>
                  {levelNames.map((n) => <option key={n} value={n}>{n}</option>)}
                  {!levelNames.includes(ix.level) && <option value={ix.level}>{ix.level} (없음)</option>}
                </select>
              </label>
              <button type="button" className="btn btn-quiet btn-sm" disabled={cfg.indexes.length <= 1}
                      onClick={() => edit((c) => c.indexes.splice(i, 1))}>인덱스 빼기</button>
            </div>
            <div className="pe-sub">
              <h5>색인할 텍스트</h5>
              <StepEditor ops={ops} slot="represent" step={ix.represent} refs={refs} onError={onError}
                          onChange={(s, structural) => edit((c) => { c.indexes[i].represent = s; }, structural)} />
            </div>
            <div className="pe-sub">
              <h5>임베딩 (벡터 검색용)</h5>
              <StepEditor ops={ops} slot="embed" step={ix.embedder} refs={refs} allowNone noneLabel="없음 · BM25 전용" onError={onError}
                          onChange={(s, structural) => edit((c) => { c.indexes[i].embedder = s; }, structural)} />
            </div>
          </li>
        ))}
      </ol>
      <button type="button" className="btn btn-quiet btn-sm" onClick={() => edit((c) => {
        const embedder = c.indexes.find((x) => x.embedder)?.embedder;
        c.indexes.push({ name: uniqueName(c.indexes.map((x) => x.name), levelNames[0] === levelNames.at(-1) ? "extra" : levelNames[0]),
          level: levelNames[0], represent: { op: "lead", params: {} }, embedder: embedder ? structuredClone(embedder) : null });
      })}>＋ 인덱스 추가</button>
      <p className="field-note">인덱스끼리 벡터 차원이 같아야 합니다.</p>
    </>
  );
}

function StagesEditor({ ops, cfg, edit, refs, onError }) {
  const stages = cfg.retrieval;
  const indexNames = cfg.indexes.map((x) => x.name);
  return (
    <>
      <ol className="pe-cards">
        {stages.map((st, i) => {
          const needsFuse = st.retrievers.length > 1;
          return (
            <li key={i} className="pe-card">
              <div className="pe-card-head">
                <strong>검색 {i + 1}단계</strong>
                <NameInput value={st.name} label="이름" onRename={(now) => edit((c) => {
                  const old = c.retrieval[i].name;
                  c.retrieval[i].name = now;
                  for (const o of c.retrieval) if (o.scope === old) o.scope = now;
                })} />
                <label className="pe-inline">범위{" "}
                  <select value={st.scope || ""} onChange={(e) => edit((c) => { c.retrieval[i].scope = e.target.value || null; })}>
                    <option value="">전체 인덱스에서</option>
                    {stages.slice(0, i).map((p) => <option key={p.name} value={p.name}>'{p.name}' 결과 안에서</option>)}
                  </select>
                </label>
                <label className="pe-inline">Top-K{" "}
                  <input type="number" min={1} max={500} className="narrow-input" value={st.top_k}
                         onChange={(e) => edit((c) => { c.retrieval[i].top_k = Number(e.target.value); }, false)} />
                </label>
                <label className="checkbox-label">
                  <input type="checkbox" checked={st.use_model_filter !== false}
                         onChange={(e) => edit((c) => { c.retrieval[i].use_model_filter = e.target.checked; }, false)} />모델명 필터
                </label>
                <MoveButtons list={stages} index={i} onMove={(a, b) => edit((c) => swap(c.retrieval, a, b))} />
                <button type="button" className="btn btn-quiet btn-sm" disabled={stages.length <= 1} onClick={() => edit((c) => {
                  const [gone] = c.retrieval.splice(i, 1);
                  for (const o of c.retrieval) if (o.scope === gone.name) o.scope = null;
                })}>단계 빼기</button>
              </div>
              <div className="pe-sub">
                <h5>검색기</h5>
                <StepList ops={ops} slot="retrieve" list={st.retrievers} min={1} addLabel="검색기 추가" refs={refs} onError={onError}
                          makeStep={(op) => ({ op, params: { ...schemaDefaults(ops.info("retrieve", op)?.schema),
                            index: st.retrievers[0]?.params?.index || indexNames[0] } })}
                          onChange={(list, structural) => edit((c) => { c.retrieval[i].retrievers = list; }, structural)} />
              </div>
              {(needsFuse || st.fuse) && (
                <div className="pe-sub">
                  <h5>융합 (검색기 결과 합치기)</h5>
                  <StepEditor ops={ops} slot="fuse" step={st.fuse} refs={refs} allowNone={!needsFuse} onError={onError}
                              onChange={(s, structural) => edit((c) => { c.retrieval[i].fuse = s; }, structural)} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      <button type="button" className="btn btn-quiet btn-sm" onClick={() => edit((c) => {
        const order = c.chunking.levels.map((l) => l.name);
        const leaf = [...c.indexes].sort((a, b) => order.indexOf(b.level) - order.indexOf(a.level))[0];
        c.retrieval.push({ name: uniqueName(c.retrieval.map((s) => s.name), "fine"), scope: c.retrieval.at(-1).name, top_k: 10,
          use_model_filter: true, fuse: null,
          retrievers: [{ op: leaf?.embedder ? "dense" : "bm25", params: { index: leaf?.name || indexNames[0] } }] });
      })}>＋ 검색 단계 추가</button>
      <p className="field-note">뒤 단계는 '범위'로 고른 앞 단계 결과 안에서만 찾습니다.</p>
    </>
  );
}

function PartBody({ ops, part, cfg, edit, refs, onError }) {
  const meta = PARTS[part];
  if (meta.kind === "levels") return <LevelsEditor ops={ops} cfg={cfg} edit={edit} refs={refs} onError={onError} />;
  if (meta.kind === "indexes") return <IndexesEditor ops={ops} cfg={cfg} edit={edit} refs={refs} onError={onError} />;
  if (meta.kind === "stages") return <StagesEditor ops={ops} cfg={cfg} edit={edit} refs={refs} onError={onError} />;
  if (meta.kind === "list") {
    return <StepList ops={ops} slot={meta.slot} list={cfg[part]} addLabel={`${PART_LABELS[part]} 단계 추가`} refs={refs} onError={onError}
                     onChange={(list, structural) => edit((c) => { c[part] = list; }, structural)} />;
  }
  return (
    <>
      {part === "generation" && (
        <label className="pe-inline">생성 모드{" "}
          <select value={cfg.mode || "rag"} onChange={(e) => edit((c) => { c.mode = e.target.value; }, false)}>
            {Object.entries(MODE_LABELS).map(([v, t]) => <option key={v} value={v}>{t} ({v})</option>)}
          </select>
        </label>
      )}
      <StepEditor ops={ops} slot={meta.slot} step={cfg[part]} refs={refs} onError={onError}
                  onChange={(s, structural) => edit((c) => { c[part] = s; }, structural)} />
    </>
  );
}

/**
 * value: 파이프라인 설정, onChange(새 설정). parts: 이 편집기가 맡는 칸.
 * locked: 보여 주기만 하는 칸 (예: 질의 실행 화면의 인덱스 부분). scope·indexVersion: 검사 방법 (/config/resolve).
 * onResolved(검사 결과): 해시·인덱스 버전·오류를 바깥에 알린다.
 */
export function PipelineEditor({ value, onChange, parts, locked = [], lockNote = "", scope = "all", indexVersion = null,
  open = [], validate = true, onResolved = () => {} }) {
  const { data: catalog } = operators.use();
  const ops = operatorIndex(catalog);
  const [result, setResult] = useState(null);
  const [inputError, setInputError] = useState(null);
  const [openParts, setOpenParts] = useState(() => new Set(open));
  const pending = useRef({ structural: false, sent: null });
  const partNodes = useRef(new Map());
  const partsKey = parts.join(",");
  const refs = { index: (value?.indexes || []).map((ix) => ix.name), level: (value?.chunking?.levels || []).map((lv) => lv.name) };
  const onChangeRef = useRef(onChange);
  const onResolvedRef = useRef(onResolved);
  onChangeRef.current = onChange;
  onResolvedRef.current = onResolved;

  /** 바뀐 설정을 서버로 검사한다. 구조를 바꿨으면 서버가 채운 기본값을 받아 온다 (입력 중에는 받지 않는다). */
  useEffect(() => {
    if (!value || !validate) return;
    const signature = JSON.stringify([value, scope, indexVersion]);
    const request = pending.current;
    if (signature === request.sent) return;
    const adopt = request.structural;
    request.structural = false;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await api("/config/resolve", { method: "POST", signal: controller.signal,
          body: { config: value, scope, index_version: indexVersion || null } });
        if (controller.signal.aborted) return;
        request.sent = signature;
        setResult(response);
        onResolvedRef.current(response);
        if (response.ok && adopt) {
          const next = structuredClone(value);
          const keys = partsKey.split(",");
          for (const key of keys) next[key] = response.config[key];
          if (keys.includes("generation")) next.mode = response.config.mode;
          request.sent = JSON.stringify([next, scope, indexVersion]);
          onChangeRef.current(next);
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          const failure = { ok: false, errors: [error.message] };
          setResult(failure);
          onResolvedRef.current(failure);
        }
      }
    }, adopt ? 0 : 350);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [value, scope, indexVersion, validate, partsKey]);

  if (!value || !catalog) return <Status loading>편집기를 준비하는 중</Status>;

  /** mutate(초안) 으로 설정을 고친다. structural: 칸 구성이 바뀜(연산자 추가·교체·이름 등) */
  const edit = (mutate, structural = true) => {
    const next = structuredClone(value);
    mutate(next);
    if (structural) pending.current.structural = true;
    setInputError(null);
    onChange(next);
  };
  const showPart = (part) => {
    setOpenParts((s) => new Set([...s, part]));
    requestAnimationFrame(() => {
      const summary = partNodes.current.get(part);
      summary?.parentElement.scrollIntoView({ block: "nearest" });
      summary?.focus();
    });
  };
  const errorText = inputError || (result && !result.ok ? `설정 오류 ${result.errors.length}개 · ${result.errors.join(" · ")}` : null);

  return (
    <div className="pe">
      {parts.length > 1 && (
        <ol className="pe-flow" aria-label="파이프라인 흐름">
          {parts.map((part) => (
            <li key={part} className={locked.includes(part) ? "is-locked" : undefined}>
              <button type="button" className="pe-flow-btn" data-tip={partSummary(ops, part, value)} onClick={() => showPart(part)}>
                <span className="pe-flow-label">{PART_LABELS[part]}</span>
                <span className="pe-flow-sum">{flowSummary(part, value)}</span>
              </button>
            </li>
          ))}
        </ol>
      )}
      {parts.map((part) => {
        const isLocked = locked.includes(part);
        const body = isLocked
          ? <p className="field-note">{lockNote || "이 칸은 고른 인덱스를 따릅니다."}</p>
          : <PartBody ops={ops} part={part} cfg={value} edit={edit} refs={refs} onError={setInputError} />;
        if (parts.length === 1) return <div key={part} className="pe-part pe-solo" data-part={part}><div className="pe-part-body">{body}</div></div>;
        return (
          <details key={part} className={`pe-part ${isLocked ? "is-locked" : ""}`.trim()} data-part={part} open={openParts.has(part)}
                   onToggle={(e) => {
                     const isOpen = e.currentTarget.open;
                     setOpenParts((s) => {
                       const next = new Set(s);
                       if (isOpen) next.add(part); else next.delete(part);
                       return next;
                     });
                   }}>
            <summary ref={(node) => { if (node) partNodes.current.set(part, node); else partNodes.current.delete(part); }}>
              <span className="pe-part-label">{PART_LABELS[part]}</span>
              <span className="pe-part-sum">{partSummary(ops, part, value)}</span>
              {isLocked && <span className="tag">인덱스 따름</span>}
            </summary>
            <div className="pe-part-body">{body}</div>
          </details>
        );
      })}
      <Status error={errorText ? new Error(errorText) : null} />
    </div>
  );
}

/** 구조 프리셋 고르기 (팀 기본 설정 기준, /config/presets). onPick(프리셋) */
export function PresetSelect({ onPick }) {
  const { data = [], error, loading } = presetList.use();
  return (
    <select value="" disabled={!data.length} onChange={(e) => {
      const preset = data.find((p) => p.id === e.target.value);
      if (preset) onPick(preset);
    }}>
      <option value="">{error ? "구조 프리셋을 불러오지 못했습니다" : loading && !data.length ? "구조 프리셋을 불러오는 중…" : "구조 프리셋 적용…"}</option>
      {data.map((p) => <option key={p.id} value={p.id} title={p.description}>{p.label}</option>)}
    </select>
  );
}

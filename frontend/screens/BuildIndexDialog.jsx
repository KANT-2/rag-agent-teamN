/** 새 인덱스 빌드: 파싱 → 청킹 계층 → 인덱스(색인 텍스트·임베딩) 편집 + 캐시 정책 → 팀 작업 큐에 넣기. */
import { useState } from "react";

import { Modal } from "../components/Modal.jsx";
import { PipelineEditor, PresetSelect } from "../components/pipeline/PipelineEditor.jsx";
import { Status } from "../components/ui.jsx";
import { api, useSession } from "../lib/api.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { watchJob } from "../lib/jobs.js";
import { CACHE_MODE_LABELS, CACHE_STAGE_LABELS, indexLabel } from "../lib/labels.js";
import { OFFLINE_PARTS } from "../lib/pipeline.js";
import { defaultConfig, indexes } from "../lib/resources.js";
import { InvalidFieldsContext, useInvalidFields } from "../lib/validity.js";

const CACHE_FIELDS = {
  enabled: { label: "캐시 사용", help: "끄면 모든 단계를 다시 계산합니다." },
  pdf_parsing: { label: "PDF 파싱", help: "PDF 내용과 파싱 설정이 같으면 재사용합니다." },
  embedding: { label: "청크 임베딩", help: "텍스트와 임베딩 설정이 같은 벡터를 재사용합니다." },
  index: { label: "인덱스 재사용", help: "같은 설정의 인덱스가 있으면 그대로 씁니다." },
  summary: { label: CACHE_STAGE_LABELS.summary },
};

/** 인덱스 빌드에 쓰는 캐시 정책 입력 (설정 스키마의 CacheConfig 를 따른다) */
function CachePolicy({ cache, onChange }) {
  const { data: schema } = useAsync((signal) => api("/config/schema", { signal }), []);
  const props = schema?.$defs?.CacheConfig?.properties;
  if (!props) return null;
  return (
    <fieldset className="cfg-section">
      <legend>캐시</legend>
      <div className="cfg-grid">
        {Object.entries(CACHE_FIELDS).map(([key, { label, help }]) => {
          const id = `build-cache-${key}`;
          const bool = props[key].type === "boolean";
          return (
            <div key={key} className={bool ? "cfg-field cfg-bool" : "cfg-field"}>
              {bool ? (
                <label className="checkbox-label" htmlFor={id}>
                  <input id={id} type="checkbox" checked={cache[key]} onChange={(e) => onChange({ ...cache, [key]: e.target.checked })} />
                  {label}
                </label>
              ) : (
                <>
                  <label className="cfg-label" htmlFor={id}>{label}</label>
                  <select id={id} value={cache[key]} onChange={(e) => onChange({ ...cache, [key]: e.target.value })}>
                    {props[key].enum.map((v) => <option key={v} value={v}>{CACHE_MODE_LABELS[v] || v}</option>)}
                  </select>
                </>
              )}
              <code className="cfg-key">cache.{key}</code>
              {help && <span className="field-note">{help}</span>}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

/** 같은 설정의 인덱스가 이미 있으면 재사용할지 다시 빌드할지 */
function matchNote(resolved, cache, all) {
  if (!resolved?.ok) return "";
  const rebuild = resolved.index_status === "ready" && (cache.enabled === false || ["write", "bypass"].includes(cache.index));
  const label = indexLabel(all.find((i) => i.index_version === resolved.index_version), all);
  if (resolved.index_status === "ready") {
    return rebuild ? `같은 설정의 인덱스(${label})를 다시 빌드합니다.` : `같은 설정의 인덱스(${label})를 그대로 씁니다.`;
  }
  return resolved.index_status === "building" ? "같은 설정의 인덱스를 빌드하는 중입니다." : "새 인덱스를 빌드합니다.";
}

export function BuildIndexDialog({ onClose, onQueued = () => {} }) {
  const sess = useSession();
  const { data: base } = defaultConfig.use();
  const { data: all = [] } = indexes.use();
  const [cfg, setCfg] = useState(null);
  const [cache, setCache] = useState(null);
  const [resolved, setResolved] = useState(null);
  const [user, setUser] = useState("web");
  const [note, setNote] = useState("");
  const [invalidField, reportInvalid] = useInvalidFields();
  if (base && !cfg) {
    setCfg(structuredClone(base));
    setCache(base.cache);
  }
  const [submit, state] = useAction(async () => {
    const checked = await api("/config/resolve", { method: "POST", body: { config: cfg, scope: "offline" } });
    if (!checked.ok) throw new Error(`설정을 확인하세요 · ${checked.errors.join(" · ")}`);
    // 검색 단계는 서버가 이 인덱스 구조에 맞춘 기본값이다 (빌드에는 쓰이지 않는다)
    const res = await api("/indexes", { method: "POST", body: { config: { ...checked.config, cache: { ...checked.config.cache, ...cache } }, user } });
    watchJob(res.job_id);
    onQueued(res.job_id);
    onClose();
  });

  return (
    <Modal id="pg-build-panel" open onClose={onClose} title="원본 PDF로 공유 인덱스 만들기" size="lg" as="form"
           bodyProps={{ noValidate: true, onSubmit: (e) => {
             e.preventDefault();
             if (invalidField) invalidField();
             else if (cfg && !state.busy && e.currentTarget.reportValidity()) submit();
           } }}>
      {cfg && (
        <>
          <p>현재 등록된 원본 PDF를 새로 파싱·청킹·임베딩합니다. 생성한 인덱스와 포함된 문서는 모든 사용자가 조회하고 검색할 수 있습니다.</p>
          <div className="pe-toolbar">
            <label>구조 프리셋{" "}
              <PresetSelect onPick={(preset) => {
                setCfg({ ...cfg, chunking: preset.config.chunking, indexes: preset.config.indexes });
                setNote(`'${preset.label}' 구조를 적용했습니다. ${preset.description}`);
              }} />
            </label>
          </div>
          <InvalidFieldsContext.Provider value={reportInvalid}>
            <PipelineEditor value={cfg} onChange={setCfg} parts={OFFLINE_PARTS} scope="offline" open={OFFLINE_PARTS}
                            onResolved={setResolved} />
          </InvalidFieldsContext.Provider>
          <details className="options">
            <summary>캐시 정책</summary>
            <div className="cfg-form"><CachePolicy cache={cache} onChange={setCache} /></div>
          </details>
          <p className="field-note">{matchNote(resolved, cache, all)}</p>
          {!sess.google_user && (
            <label className="field">요청자 <input type="text" value={user} onChange={(e) => setUser(e.target.value)} /></label>
          )}
        </>
      )}
      <Status error={state.error} loading={state.busy}>{state.busy ? "등록하는 중…" : note}</Status>
      <footer className="modal-foot">
        <button type="button" className="btn btn-quiet" onClick={onClose}>취소</button>
        <button type="submit" className="btn btn-primary" disabled={state.busy || !cfg}>대기열에 추가</button>
      </footer>
    </Modal>
  );
}

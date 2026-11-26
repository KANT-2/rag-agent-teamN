import { useSuggestedName, useTakenAliases } from "../../lib/suggest-name.js";
import { OptionExamples } from "../../components/OptionExamples.jsx";
import { StageIntro } from "../../components/Glossary.jsx";
import { Field, FieldSet, Select, TextArea, TextInput } from "../../components/form.jsx";
import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { LAB_STAGE_LABELS } from "../../lib/labels.js";
import { CreateDialogFooter, useMatches, VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";

/** 검색에 쓸 수 있는 입력 버전: 단계 → 검색 방식 · 세는 단위 (이름은 LAB_STAGE_LABELS) */
export const SEARCH_SOURCES = {
  chunking: { method: "BM25", count: "청크" },
  embedding: { method: "벡터 검색", count: "벡터" },
};

export function SearchSetupDialog({ initial, onClose, onQueued, onOpenResult }) {
  const [purpose,setPurpose]=useState(initial.purpose || "");
  const [stage, setStage] = useState(initial.source?.stage || "chunking");
  const [source, setSource] = useState(initial.source || null);
  const [question, setQuestion] = useState(initial.question || "");
  const [topK, setTopK] = useState(initial.request?.top_k ?? 10);
  const [input, setInput] = useState(initial.request?.level || initial.request?.index || "");
  const retrySource = useAsync((signal) => api(`/data/versions/${stage}`, { signal, query: {
    status: "done", search: source.record_id, limit: 6,
  } }), [stage, source?.record_id], { enabled: Boolean(source && source === initial.source), keep: false });
  const record = retrySource.data?.records.find((candidate) =>
    candidate.kind === source?.kind && candidate.record_id === source?.record_id) || source;
  const inputLabel = stage === "chunking" ? "청킹 계층" : "임베딩 인덱스";
  const inputNames = stage === "chunking" ? (record?.chunking?.levels || []).map(({ name }) => name) : record?.indexes || [];
  const inputOptions = [...new Set(input ? [...inputNames, input] : inputNames)];
  const query = question.trim();
  const count = Number(topK);
  const valid = Boolean(source && query && Number.isInteger(count) && count >= 1 && count <= 500);
  const body = valid ? {
    stage, source: { kind: source.kind, record_id: source.record_id }, question: query, top_k: count,
    [stage === "chunking" ? "level" : "index"]: input || null,
  } : null;
  const matches = useMatches("/data/versions/search", body, valid);
  const existing = matches.data?.selected;
  const takenAliases = useTakenAliases("search");
  const [alias, setAlias] = useSuggestedName([question || "검색", `후보 ${topK}`], takenAliases);
  const [enqueue, job] = useAction(async () => {
    await api("/data/versions/search/jobs", { method: "POST", sendKey: true, body: { ...body, alias, purpose } });
    onQueued();
  });

  return <Modal open title="찾아보기" onClose={onClose} as="form" bodyProps={{
    id: "search-setup", onSubmit: (event) => {
      event.preventDefault();
      if (matches.data) enqueue();
    },
  }} footer={<CreateDialogFooter formId="search-setup" onClose={onClose} existing={existing} onOpen={onOpenResult}
    openLabel="기존 결과 열기" startLabel="찾아보기 실행" rerunLabel="다시 찾아보기" busy={job.busy} disabled={!matches.data} />}>
    <div className="settings-example-layout"><div className="settings-controls">
    <StageIntro name="retrieval" />
    <Field label="이번에 확인하고 싶은 것 (선택)"><TextInput value={purpose} onChange={event=>setPurpose(event.target.value)} maxLength={2000} placeholder="예: 조각을 키우면 앞뒤 설명을 함께 찾을까요?"/></Field>
    <Field label="별칭"><TextInput value={alias} onChange={(event) => setAlias(event.target.value)} maxLength={120} placeholder="겹치지 않는 이름을 미리 채워 뒀어요" /></Field>
    <FieldSet legend="입력 버전">
      <Field label="검색 방식" inline><Select aria-label="검색 방식" value={stage} onChange={(event) => {
          setStage(event.target.value);
          setSource(null);
          setInput("");
        }}>
          {Object.entries(SEARCH_SOURCES).map(([id, { method }]) =>
            <option key={id} value={id}>{method} · {LAB_STAGE_LABELS[id]} 버전</option>)}
        </Select>
      </Field>
      <VersionPicker key={stage} stage={stage} label={LAB_STAGE_LABELS[stage]} placeholder="문서명 또는 버전"
        name="retrieval-source"
        selected={record} onSelect={(selected) => {
          setSource(selected);
          if (selected.kind !== source?.kind || selected.record_id !== source?.record_id) setInput("");
        }} describe={(item) => {
          const total = stage === "chunking" ? item.chunk_count : item.vector_count;
          return {
            title: item.filename || (item.kind === "index" ? LAB_STAGE_LABELS.index : `${LAB_STAGE_LABELS[stage]} 버전`),
            summary: versionSummary(item, item.method || item.model,
              total != null && `${SEARCH_SOURCES[stage].count} ${total.toLocaleString("ko")}개`),
          };
        }} />
    </FieldSet>
    <p className="note">조각을 많이 고를수록 빠뜨리는 게 줄지만 느려져요.</p>
    <FieldSet legend="검색 설정">
      <LoadState loading={retrySource.loading} error={retrySource.error} retry={retrySource.reload}>
        선택한 입력 버전의 설정을 불러오는 중이에요.
      </LoadState>
      <Field label="질문"><TextArea value={question} rows={3} maxLength={4000} placeholder="예: 토너 교체 방법" required
          onChange={(event) => setQuestion(event.target.value)} />
      </Field>
      <div className="inline-form">
        <Field label="먼저 고를 조각 수 (1~500, 추천 10)"><TextInput controlWidth="6rem" type="number" min={1} max={500} value={topK} required
            onChange={(event) => setTopK(event.target.value)} />
        </Field>
        {inputOptions.length > 0 && <Field label={inputLabel} inline><Select aria-label={inputLabel} value={input} onChange={(event) => setInput(event.target.value)}>
            <option value="">기본값</option>
            {inputOptions.map((name) => <option key={name}>{name}</option>)}
          </Select>
        </Field>}
      </div>
    </FieldSet>
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>같은 입력과 설정의 검색 기록을 확인하는 중이에요.</LoadState>
    {existing && <p className="note version-metadata">같은 질문, 입력 버전과 설정으로 저장한 검색 결과가 있어요.
      {" "}기존 결과 열기로 바로 확인해요.</p>}
    <Status error={job.error} />
    </div>
    <OptionExamples stage={stage==='embedding'?'dense':'bm25'} current={{step:{op:stage==='embedding'?'dense':'bm25',params:{top_k:initial.request?.top_k ?? 10}}}} changed={{step:{op:stage==='embedding'?'dense':'bm25',params:{top_k:Number(topK)||10}}}} source={source && {kind:source.kind,record_id:source.record_id}} sourceStage={stage} question={question} />
    </div>
  </Modal>;
}

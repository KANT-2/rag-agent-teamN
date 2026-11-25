import { glossary } from "../../lib/glossary.js";
import { Term } from "../../components/Glossary.jsx";
import { FriendlyError } from "../../components/FriendlyError.jsx";
import { displayIdentity } from "../../lib/format.js";
import { ArtifactLink, PdfLink, PdfSourceLinks, ProvenanceLine } from "../../components/previews.jsx";
import { Row, Status, StatusTag, Tag } from "../../components/ui.jsx";
import { api, isAbort } from "../../lib/api.js";
import { fmtMs, fmtShort } from "../../lib/format.js";
import { sourcePageLabel } from "../../lib/source-pages.js";
import { useAsync } from "../../lib/hooks.js";
import { stageKind, stageLabel, statusLabel } from "../../lib/labels.js";

const RETRIEVAL = new Set(["dense_retrieval", "bm25_retrieval", "rrf_fusion", "weighted_fusion", "result_fusion", "reranking",
  "expand_parent", "expand_section", "expand_neighbors", "mmr", "limit", "min_score"]);
const CACHEABLE = new Set(["pdf_parsing", "embedding", "query_embedding", "dense_retrieval", "bm25_retrieval", "rrf_fusion", "reranking", "llm_generation"]);

async function loadRef(ref, signal) {
  if (!ref?.artifact) return { data: ref?.inline, summary: ref?.summary || ref };
  try {
    const item = await api("/artifacts/item", { query: { path: ref.artifact }, signal });
    return { data: item.data, summary: ref.summary, path: ref.artifact };
  } catch (error) {
    if (isAbort(error)) throw error;
    return { summary: ref.summary, error };
  }
}

function Facts({ pairs }) {
  const rows = pairs.filter(([, value]) => value != null && value !== "" && (!Array.isArray(value) || value.length));
  return rows.length > 0 && <dl className="facts stage-facts">{rows.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{Array.isArray(value) ? value.join(", ") : typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl>;
}

function StageSection({ title, children }) {
  return <section className="stage-section"><h4 className="sub-label">{title}</h4>{children}</section>;
}

function Messages({ messages }) {
  return messages?.length > 0 && <div className="msg-list">{messages.map((message, i) => <div key={i} className={`msg msg-${message.role}`}>
    <div className="msg-role">{message.role} <span className="faint small">· {(message.content || "").length.toLocaleString("ko")}자</span></div>
    <pre className="msg-body">{message.content || ""}</pre>
  </div>)}</div>;
}

function ChunkCards({ rows, index, full = false }) {
  const list = (rows || []).filter((row) => row?.chunk_id || typeof row === "string").slice(0, 40)
    .map((row) => typeof row === "string" ? { chunk_id: row } : row);
  const need = list.filter((row) => !row.text || !row.source_file || row.vector_row == null).map((row) => row.chunk_id);
  const { data: lookup } = useAsync((signal) => api(`/indexes/${encodeURIComponent(index)}/provenance`,
    { query: { chunk_id: need }, signal }), [index, JSON.stringify(need)], { enabled: Boolean(index && need.length), keep: false });
  const byId = new Map((lookup || []).map((item) => [item.chunk.chunk_id, item]));
  return list.length > 0 && <ol className="rows compact">{list.map((row, i) => {
    const source = byId.get(row.chunk_id);
    const chunk = source?.chunk || {};
    const hit = {
      ...chunk, ...row, source_file: row.source_file || chunk.source_file,
      vector_row: row.vector_row ?? source?.vector_row,
      applicable_models: row.applicable_models || row.models || chunk.applicable_models,
    };
    const score = row.score ?? row.rerank_score ?? row.rrf_score;
    const text = row.text || chunk.text;
    return <Row key={i} rank={row.rank ?? row.final_rank ?? row.new_rank ?? i + 1}
      title={row.section_title || row.section || chunk.section_title || `문서 조각 ${i + 1}`} tip={row.chunk_id}
      aside={score == null ? null : <span className="mono small">{Number(score).toFixed(4)}</span>}
      meta={[hit.source_file, sourcePageLabel(hit), row.token_count && `${row.token_count} tok`,
        row.ranks && Object.entries(row.ranks).map(([name, value]) => `${name} ${value ?? "-"}`).join(" / "),
        row.original_rank && `원래 ${row.original_rank}위`].filter(Boolean).join(" · ")}
      extra={<ProvenanceLine hit={{ ...hit, text }} indexVersion={index} />} body={full ? null : text}>
      {full && text && <pre className="chunk-full">{text}</pre>}
    </Row>;
  })}</ol>;
}

function StageContent({ stage, input, output, stages, index }) {
  const inp = input.data || {};
  const out = output.data || {};
  const summary = output.summary || out.summary || {};
  const snapshot = stage.config_snapshot || {};
  const name = stageKind(stage.stage_name);
  const messages = inp.messages || out.request?.messages;
  const prompt = name === "llm_generation" && !messages ? stages.find((item) => stageKind(item.stage_name) === "prompt_construction") : null;
  const sibling = useAsync((signal) => loadRef(prompt.output_reference, signal), [prompt], { enabled: Boolean(prompt) });
  if (name === "rag_pipeline") return <>
    <StageSection title="질문"><p className="stage-question">{inp.question || "-"}</p></StageSection>
    <details className="details-block"><summary>설정 식별 정보 자세히</summary><Facts pairs={[["설정 해시", snapshot.config_hash], ["인덱스", index]]} /></details>
  </>;
  if (name === "query_processing") return <StageSection title={<Term name="query" />}>
    <Facts pairs={[["원문", out.raw_question || inp.question], ["정규화", out.normalized], ["찾은 모델명", out.detected_models],
      ["모델 필터", out.model_filter?.length ? out.model_filter : "없음"], ["검색 결과 수", out.top_k]]} />
    {out.steps?.length > 0 && <ol className="rows compact">{out.steps.map((step, i) =>
      <Row key={i} rank={i + 1} title={step.label || step.op} meta={step.before === step.after ? "질문 그대로" : `${step.before} → ${step.after}`} />)}</ol>}
  </StageSection>;
  if (name === "query_embedding") return <StageSection title={<Term name="query_embedding" />}>
    <Facts pairs={[["임베딩 입력", inp.text], ["모델", summary.model], ["차원", summary.dim], ["노름", summary.norm],
      ["벡터 앞 8개 값", Array.isArray(summary.head) && summary.head.map((value) => Number(value).toFixed(4)).join("  ")]]} />
  </StageSection>;
  if (RETRIEVAL.has(name) || /^(post|retrieve|fuse)\./.test(stage.operator || "")) {
    const rows = out.results || out.fused || out.rerank || [];
    return <>
      <Facts pairs={[["질문 토큰", out.query_tokens], ["필터", inp.filter], ["요청 수", inp.top_k], ["대상 인덱스", inp.index],
        ["벡터 검색", out.request ? `${out.request.collection} · top_k ${out.request.top_k}${out.request.exact ? " · 정확 검색" : ""}` : null],
        ["범위", inp.scope ? `'${inp.scope.from}' 결과 안 · ${inp.scope.level} 계층 ${inp.scope.n_allowed}개` : null],
        ["입력 후보", inp.candidates?.length], ["합친 목록", inp.dense && `벡터 ${inp.dense.length} · BM25 ${inp.bm25?.length || 0}`]]} />
      {rows.length > 0 && <StageSection title={`결과 청크 (${rows.length}건)`}><ChunkCards rows={rows} index={index} /></StageSection>}
    </>;
  }
  if (name === "context_assembly") return <>
    <Facts pairs={[["넣은 청크", summary.included ?? out.included?.length], ["뺀 청크", summary.excluded ?? out.excluded?.length], ["문맥 토큰", summary.tokens]]} />
    {out.included?.length > 0 && <StageSection title="LLM에 넣은 문맥"><ChunkCards rows={out.included} index={index} full /></StageSection>}
    {out.excluded?.length > 0 && <StageSection title="뺀 청크와 이유"><ul className="rows compact">{out.excluded.map((row, i) =>
      <Row key={i} title={`뺀 근거 ${i + 1}`} tip={row.chunk_id} meta={row.reason} />)}</ul></StageSection>}
  </>;
  if (name === "prompt_construction") return <>
    <StageSection title={<Term name="prompt" />}><Messages messages={out.messages} /></StageSection>
    <Facts pairs={Object.entries(out.labels || {}).map(([key, value]) => [key, value?.chunk_id || value])} />
  </>;
  if (name === "llm_generation") {
    const promptMessages = messages || sibling.data?.data?.messages;
    return <>
      <StageSection title="답변"><pre className="answer-box">{out.answer || "(답변 없음)"}</pre></StageSection>
      <Facts pairs={[["모델", [snapshot.provider, snapshot.model].filter(Boolean).join(" · ")],
        ["토큰", out.usage?.input != null ? `${out.usage.input} → ${out.usage.output}` : null],
        ["비용", out.cost_usd != null ? `$${Number(out.cost_usd).toFixed(6)}` : summary.cost_usd ?? "미설정"],
        ["지연", out.latency_ms != null || summary.latency_ms != null ? fmtMs(out.latency_ms ?? summary.latency_ms) : null],
        ["캐시", out.cached ? "캐시된 응답" : null], ["temperature", snapshot.temperature], ["최대 출력 토큰", snapshot.max_output_tokens],
        ["메모", out.notes]]} />
      {promptMessages?.length > 0 && <details className="details-block" open><summary>프롬프트 ({promptMessages.length}개 메시지)</summary>
        <Messages messages={promptMessages} /></details>}
    </>;
  }
  if (name === "citation_validation") return <>
    <Facts pairs={[["결과", out.status ? statusLabel(out.status) : summary.status], ["메모", out.notes]]} />
    <StageSection title="검증한 답변"><pre className="answer-box">{inp.answer || ""}</pre></StageSection>
    {out.citations?.length > 0 && <StageSection title={`인용 (${out.citations.length})`}><ul className="rows compact">{out.citations.map((citation, i) =>
      <Row key={i} title={`근거 ${citation.label || i + 1}`} tip={citation.chunk_id} meta={citation.source_file}
        aside={<Tag className={citation.exists_in_context ? "tag-ok" : "tag-err"}>{citation.exists_in_context ? "문맥에 있음" : "문맥에 없음"}</Tag>}>
        <PdfSourceLinks source={citation} citation />
        {citation.notes?.length > 0 && <p className="note">{citation.notes.join(" · ")}</p>}
      </Row>)}</ul></StageSection>}
  </>;
  if (name === "pdf_parsing") return <>
    <Facts pairs={[["파일", inp.file], ["제목", out.document?.title], ["쪽 수", summary.pages ?? out.document?.page_count],
      ["실패한 쪽", summary.failed_pages], ["문서 모델", summary.document_models], ["파싱 시간", summary.parse_ms_total != null ? fmtMs(summary.parse_ms_total) : null]]} />
    {inp.file && <PdfLink file={inp.file} page={1} />}
  </>;
  const facts = Object.entries({ ...summary, ...(Array.isArray(out) ? {} : out) }).filter(([, value]) =>
    value == null || typeof value !== "object" || Array.isArray(value));
  if (name === "chunking") return <>
    <Facts pairs={facts} />
    {Object.entries(out.levels || {}).map(([level, item]) => <StageSection key={level} title={`계층 '${level}'`}>
      <Facts pairs={Object.entries(item.stats || {})} /><ChunkCards rows={item.first_chunks} />
    </StageSection>)}
    <ChunkCards rows={out.first_chunks} />
  </>;
  if (name === "index_text") return <>
    <Facts pairs={facts} />
    {out.examples?.length > 0 && <StageSection title="색인한 텍스트 예시">{out.examples.map((item, i) =>
      <div key={i} className="msg"><div className="msg-role mono">{item.chunk_id}</div><pre className="msg-body">{item.text}</pre></div>)}</StageSection>}
  </>;
  return facts.length ? <Facts pairs={facts} /> : <p className="small faint">요약할 내용이 없어요. 원시 데이터를 보세요.</p>;
}

export function StageDetail({ stage, stages, index, heading, operatorLabel }) {
  const [inputRef, outputRef] = [stage.input_reference, stage.output_reference];
  const load = useAsync((signal) => Promise.all([loadRef(inputRef, signal), loadRef(outputRef, signal)]), [stage], { keep: false });
  const [input, output] = load.data || [];
  const artifacts = [...new Set([inputRef?.artifact, outputRef?.artifact, ...(stage.artifacts || [])].filter(Boolean))];
  const raw = (ref, prior) => JSON.stringify(ref?.data ?? ref?.summary ?? prior ?? {}, displayIdentity, 2);
  return <div id="trace-stage-detail" className="stage-detail">
    <div className="block-head">
      <h3 id="stage-name-title" className="mono" tabIndex={-1} ref={heading} data-tip={stage.stage_name}>{stageLabel(stage.stage_name, operatorLabel)}</h3>
      <div className="meta-line"><StatusTag status={stage.status} /><Tag>{((stage.duration_ms||0)/1000).toFixed(3)}초</Tag>
        {(stage.cache_hit != null || CACHEABLE.has(stageKind(stage.stage_name))) && <Tag className={stage.cache_hit === 1 ? "tag-ok" : ""}
          data-tip={stage.cache_key}>{stage.cache_hit === 1 ? `캐시 적중 · 약 ${fmtShort(stage.cache_saved_ms || 0)} 절약`
            : stage.cache_hit === 0 ? "캐시 미적중 (저장함)" : "캐시 안 씀"}</Tag>}</div>
    </div>
    {artifacts.length > 0 && <div id="stage-artifact-links" className="actions">{artifacts.map((path) =>
      <ArtifactLink key={path} path={path} label={`산출물 열기 · ${path.split("/").pop()}`} />)}</div>}
    {stage.error_message && <FriendlyError error={stage.error_message} />}
    <div id="stage-view" className="stage-view" aria-live="polite">
      <Status error={load.error || input?.error || output?.error} loading={load.loading}>{load.loading && "내용을 불러오는 중…"}</Status>
      {input && output && <StageContent {...{ stage, stages, input, output }} index={index || stage.config_snapshot?.index_version} />}
    </div>
    <details className="details-block" id="stage-raw">
      <summary>원시 데이터</summary><div className="io-grid">
        <div><h4 className="sub-label">입력</h4><pre id="stage-input-json" className="code-box">{raw(input, inputRef)}</pre></div>
        <div><h4 className="sub-label">출력</h4><pre id="stage-output-json" className="code-box">{raw(output, outputRef)}</pre></div>
      </div>
      <h4 className="sub-label">설정 스냅샷</h4><pre id="stage-config-json" className="code-box">{JSON.stringify(stage.config_snapshot || {}, null, 2)}</pre>
    </details>
  </div>;
}

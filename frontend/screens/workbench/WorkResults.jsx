import { friendlyNotes } from "../../lib/model-notes.js";
import { EmbeddingLearning } from "../../components/EmbeddingLearning.jsx";
import { Field, Select } from "../../components/form.jsx";
import { useRef, useState } from "react";
import { href } from "../../lib/router.js";
import { fmtRatio } from "../../lib/format.js";
import { statusLabel } from "../../lib/labels.js";
import { isCitationSource, sourcePages, sourcePageLabel } from "../../lib/source-pages.js";
import { operators } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { ArtifactLink, FigureThumbnails, HitList, PdfLink, PdfSourceLinks, VectorLink } from "../../components/previews.jsx";
import { LoadState, Track } from "../../components/ui.jsx";

export function PdfImage({ page, src }) {
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const image = attempt ? `${src}${src.includes("?") ? "&" : "?"}retry=${attempt}` : src;
  return <div className="work-pdf-image">
    {failed ? <LoadState error="원본 PDF를 불러오지 못했어요." retry={() => {
      setAttempt((value) => value + 1);
      setFailed(false);
    }} /> : <img alt={`원본 PDF ${page}쪽`} loading="lazy" decoding="async" src={image} onError={() => setFailed(true)} />}
  </div>;
}

function PdfFigure({ pdf, source }) {
  const { page } = pdf;
  const src = source.image(page);
  return (
    <figure className="work-pdf-figure">
      <figcaption className="block-head">
        <strong>원본 PDF {page}쪽</strong>
        {source.filename && <PdfLink file={source.filename} page={page}
          saved={("source_text" in pdf || "text" in pdf) ? { text: pdf.source_text ?? pdf.text, printedPage: pdf.printed_page, image: src } : undefined} />}
      </figcaption>
      <PdfImage key={src} page={page} src={src} />
    </figure>
  );
}

function ResultRow({ row, position, itemRef }) {
  if (typeof row === "number") return <li className="mono">{position + 1}번째 값 · {row.toFixed(6)}</li>;
  if (row.role) {
    const roles = { system: "시스템 지시문", user: "사용자 메시지", assistant: "어시스턴트 메시지" };
    return <li><strong>{roles[row.role] || row.role}</strong><pre className="code-box">{row.content}</pre></li>;
  }
  const title = [row.level, row.section_title || row.source_file || `문서 조각 ${position + 1}`].filter(Boolean).join(" · ");
  const metrics = [
    row.token_count != null ? `${row.token_count}토큰` : null,
    row.applicable_models?.join(", "),
    row.exists_in_context === false ? "문맥에 없는 인용" : null,
    row.page_matches === false ? "쪽 번호 불일치" : null,
    row.model_applicable === false ? "질문 모델과 불일치" : null,
  ].filter(Boolean);
  return (
    <li ref={itemRef} className="work-row" tabIndex={-1}>
      <strong>{title}</strong>
      {metrics.length > 0 && <p className="small faint">{metrics.join(" · ")}</p>}
      <PdfSourceLinks source={row} passage={row.text} />
      {row.text && <pre className="code-box">{row.text}</pre>}
      {row.notes?.length > 0 && <p className="note">{row.notes.join(" · ")}</p>}
    </li>
  );
}

export function ParsedPage({ result, source, scrollContent = false }) {
  const { page, text } = result.pdf;
  const { images = [], tables = [], links = [] } = result.rows[0] || {};
  const scrollProps = scrollContent ? { tabIndex: 0, role: "region", "aria-label": "추출 텍스트와 세부 결과" } : {};
  return (
    <section className="work-preview-columns">
      <PdfFigure pdf={result.pdf} source={source} />
      <div className="form-stack work-parsed-pane">
        <h3>추출 텍스트</h3>
        <div className="form-stack work-parsed-content" {...scrollProps}>
          <pre className="code-box work-preview-text" tabIndex={scrollContent ? undefined : 0}>{text || "(추출된 텍스트 없음)"}</pre>
          {images.length > 0 && <section className="work-extract" aria-label="추출된 그림"><h4 className="sub-label">추출된 그림 {images.length}개</h4>
            <div className="pdf-extracted-gallery"><FigureThumbnails images={images} file={source.filename} page={page} /></div>
          </section>}
          {tables.length > 0 && <section className="work-extract" aria-label="추출된 표"><h4 className="sub-label">추출된 표 {tables.length}개</h4>
            {tables.map((table, i) => <div key={i} className="work-preview-scroll">
              <table className="data-table"><caption>표 {i + 1}</caption>
                <tbody>{table.rows.map((row, j) => <tr key={j}>{row.map((value, k) => <td key={k}>{value}</td>)}</tr>)}</tbody>
              </table>
            </div>)}
          </section>}
          {links.length > 0 && <section className="work-extract" aria-label="PDF 내부 링크"><h4 className="sub-label">PDF 내부 링크 {links.length}개</h4>
            <ul className="rows">{links.map((link, i) => <li key={i}>
              <button type="button" className="link-btn" onClick={() => source.goTo(link.target_page)}>
                {link.text || "내부 링크"} · PDF {link.target_page}쪽
              </button>
            </li>)}</ul>
          </section>}
        </div>
      </div>
    </section>
  );
}

function ChunkPage({ result, source }) {
  const { page, text, page_start: start, page_end: end } = result.pdf;
  const span = Math.max(1, end - start);
  const cards = useRef(new Map());
  const groups = result.config.levels.map(({ name }) => [name, result.rows.filter((row) => row.level === name)]);
  const tones = ["s1", "s2", "s3", "s4"];
  return (
    <div className="form-stack">
      <div className="work-preview-columns">
        <PdfFigure pdf={result.pdf} source={source} />
        <div className="form-stack">
          <h3>{start == null ? "추출한 원문" : "청킹에 사용한 원문"}</h3>
          <pre className="code-box work-preview-text" tabIndex={0}>{text || "(추출된 텍스트 없음)"}</pre>
          {start == null && <p className="note">이 쪽은 청킹 범위에서 빠졌어요.</p>}
        </div>
      </div>
      <h3>이 쪽을 포함한 청크 {result.total}개</h3>
      {result.rows.length > 0 && start != null && <div className="chunk-lanes" aria-label="쪽 안의 청크 위치">
        {groups.map(([name, rows], group) => <div key={name} className="lane">
          <span className="lane-label mono">{name}</span>
          <div className="lane-track">{rows.map((row, index) => {
            const from = Math.max(row.char_start, start);
            const to = Math.min(row.char_end, end);
            return <button key={row.chunk_id} type="button" className={`lane-seg ${tones[group % 4]} ${index % 2 ? "alt" : ""}`}
              style={{ left: `${((from - start) / span) * 100}%`, width: `${Math.max(0.6, ((to - from) / span) * 100)}%` }}
              data-tip={`${name} ${index + 1} · ${row.text.length}자 · 문자 ${row.char_start}–${row.char_end}`}
              aria-label={`${name} 청크 ${index + 1}로 이동`} onClick={() => {
                const card = cards.current.get(row.chunk_id);
                card?.scrollIntoView({ block: "nearest" });
                card?.focus({ preventScroll: true });
              }} />;
          })}</div>
        </div>)}
      </div>}
      {groups.filter(([, rows]) => rows.length).map(([name, rows]) => <section key={name} className="chunk-level form-stack">
        <h4 className="sub-label">{name}</h4>
        <ol className="rows work-result-rows">{rows.map((row) =>
          <ResultRow key={row.chunk_id} row={row} itemRef={(node) => {
            if (node) cards.current.set(row.chunk_id, node);
            else cards.current.delete(row.chunk_id);
          }} />)}</ol>
      </section>)}
    </div>
  );
}

function Evidence({ rows, embed = false, source }) {
  const entries = rows.flatMap((row, index) => {
    const chunk = row.chunk || row;
    const pageSource = isCitationSource(row) ? { ...chunk, ...row } : chunk;
    const pages = sourcePages(pageSource);
    return pages.map((page) => ({ row, chunk, pageSource, page, ordinal: index + 1 }));
  });
  const [selected, select] = useState(0);
  if (!entries.length) return null;
  const { row, chunk, pageSource, page } = entries[selected] ?? entries[0];
  const evidenceSource = source.filename || !chunk.source_file ? source : {
    ...source, filename: chunk.source_file, image: (page) => source.image(page, chunk.source_file),
  };
  return (
    <div className="form-stack">
      <Field label="원본에서 확인할 근거"><Select value={entries[selected] ? selected : 0} onChange={(event) => select(Number(event.target.value))}>
          {entries.map(({ row, chunk, page, ordinal }, index) => <option key={index} value={index}>
            {embed ? `벡터 ${row.vector_row}행` : row.rank ? `${row.rank}위` : `근거 ${ordinal}`}
            {!source.filename && chunk.source_file ? ` · ${chunk.source_file}` : ""} · PDF {page}쪽
          </option>)}
        </Select>
      </Field>
      <p className="small faint">{sourcePageLabel(pageSource)}</p>
      <div className="work-evidence-source">
        <PdfFigure pdf={{ page }} source={evidenceSource} />
        {embed && <div className="form-stack">
          <h3>임베딩 입력 텍스트</h3>
          <pre className="code-box work-preview-text" tabIndex={0}>{row.search_text || chunk.text}</pre>
          <p className="small faint">{row.dim}차원 · 벡터 크기 {fmtRatio(row.norm)}</p>
          <pre className="code-box" aria-label="벡터 앞 8개 값">{row.head.join("  ")}</pre>
          <div className="actions"><VectorLink indexVersion={row.index_version} row={row.vector_row} /></div>
        </div>}
      </div>
    </div>
  );
}

function SimilarityTable({ labels, similarity }) {
  if (!similarity?.length) return null;
  return (
    <div className="work-preview-scroll">
      <table className="data-table matrix">
        <caption>현재 벡터의 코사인 유사도</caption>
        <thead><tr><th scope="col">벡터</th>{labels.map((label) => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{similarity.map((row, i) => <tr key={labels[i]}><th scope="row">{labels[i]}</th>
          {row.map((value, j) => <td key={labels[j]} className={`cell ${value > 0.6 ? "hi" : ""}`}
            style={{ "--v": Math.max(0, Math.min(1, value)) }}>{value.toFixed(3)}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
  );
}

export const WORK_EVIDENCE_STAGES = new Set(["dense", "bm25", "fusion", "rerank", "context", "validation"]);

function WorkResultBody({ stage, result, offset = 0, source }) {
  if (stage === "parse" && result.pdf) return <ParsedPage result={result} source={source} />;
  if (stage === "chunking" && result.pdf) return <ChunkPage result={result} source={source} />;
  if (stage === "embed") return <div className="form-stack">
    <EmbeddingLearning result={result} />
    <Evidence rows={result.rows} embed source={source} key={offset} />
    <SimilarityTable labels={result.rows.map((row) => `${row.vector_row}행`)} similarity={result.similarity} />
  </div>;
  const ranked = result.rows.some((row) => row?.rank != null);
  const evidence = WORK_EVIDENCE_STAGES.has(stage);
  return (
    <div className="form-stack">
      {result.rows.length > 0 && <div className={evidence ? "work-preview-columns" : undefined}>
        {evidence && <Evidence rows={result.rows} source={source} key={offset} />}
        {ranked
          ? <HitList hits={result.rows} indexVersion={result.index_version} className="rows work-result-rows" />
          : <ol className="rows work-result-rows">{result.rows.map((row, i) => <ResultRow key={i} row={row} position={offset + i} />)}</ol>}
      </div>}
      {result.excluded?.length > 0 && <section className="work-extract" aria-label="제외된 근거"><h4 className="sub-label">제외된 근거 {result.excluded.length}개</h4>
        <p className="small">{Object.entries(result.excluded.reduce((counts, row) => ({ ...counts, [row.reason]: (counts[row.reason] || 0) + 1 }), {})).map(([reason, count]) => `${reason} ${count}개`).join(" · ")}</p>
      </section>}
    </div>
  );
}

export function WorkResultPanel({ stage, result, label, offset, source }) {
  const summary = result?.summary;
  const artifact = result?.pdf?.artifact || summary?.artifact;
  const { data: catalog } = operators.use();
  return (
    <article className={label ? "work-arm" : undefined}>
      {label && <h3>{label}</h3>}
      {summary ? <div className="form-stack">
        <div className="beginner-result" aria-label="결과 한눈에 보기">
          {stage === 'parse' && <><p>문서 {summary.pages ?? result.pdf?.page_count ?? 0}쪽에서 글과 표를 꺼냈어요.</p>{(summary.cache_hit || summary.reused_documents>0) && <p>저장된 문서 읽기 결과를 다시 써요{summary.reused_documents?` · 문서 ${summary.reused_documents}개`:''}.</p>}</>}
          {stage === 'chunking' && <><p>조각 {summary.chunks?.toLocaleString('ko')}개를 만들었어요.{summary.avg_chars != null && ` 평균 ${summary.avg_chars}자예요.`}</p>
            <ol className="rows">{result.rows.slice(0,3).map((row,i) => <li key={i}><strong>조각 예시 {i+1}</strong><p>{row.text?.slice(0,250)}</p><PdfSourceLinks source={row} /></li>)}</ol></>}
          {stage === 'embed' && <p>조각 {summary.chunks ?? result.total}개를 찾아볼 수 있게 준비했어요.</p>}
          {['dense','bm25','fusion','rerank'].includes(stage) && <><p>찾은 조각 중 앞의 다섯 개예요. 막대가 길수록 이 방법에서 점수가 높아요.</p><ol className="rows">{result.rows.slice(0,5).map((row,i) => {
            const score = Number(row.score ?? row.rrf_score ?? row.rerank_score ?? 0);
            const max = Math.max(...result.rows.slice(0,5).map(hit => Number(hit.score ?? hit.rrf_score ?? hit.rerank_score ?? 0)),.000001);
            return <li key={i}>{i+1}위 <PdfSourceLinks source={row.chunk || row} /><Track pct={Math.max(0,score/max)*100} /><span>{score.toFixed(3)}</span></li>;
          })}</ol></>}
          {stage === 'generation' && summary.answer && <p>답이 도착했어요. 아래 답과 근거 쪽수를 함께 확인해 보세요.</p>}
        </div>
        <p className="small faint">{stageSettingSummary(stage, result.config, catalog)}</p>
        {result.question && !result.query && <div className="kv-row"><span>질문</span><span>{result.question}</span></div>}
        {summary.answer && <p className="comparison-answer">{summary.answer}</p>}
        {stage === 'generation' && <section aria-label="답의 근거 쪽수"><h3>답의 근거 쪽수</h3>
          {result.citations?.length ? <ul className="rows">{result.citations.map((citation,i) => <li key={i}><PdfSourceLinks source={citation} citation /></li>)}</ul>
            : <p className="note">답에 붙은 근거 쪽수를 확인하지 못했어요. 근거 확인역에서 결과를 살펴보세요.</p>}
        </section>}
        {stage === "generation" && !summary.answer?.trim() &&
          <p className="note">이 실행의 답변 본문이 비어 있어요. 최대 출력 토큰을 조정한 뒤 다시 실행할 수 있어요.</p>}
        {result.query && <div className="kv-box">
          <div className="kv-row"><span>원래 질문</span><span>{result.query.raw_question}</span></div>
          <div className="kv-row"><span>처리한 질문</span><span>{result.query.normalized}</span></div>
        </div>}
        <p className="small faint">{[
          summary.pages != null ? `PDF ${result.pdf?.page_count ?? summary.pages}쪽` : null,
          result.pdf?.printed_page ? `인쇄 ${result.pdf.printed_page}쪽` : null,
          result.pdf?.section_title,
          summary.chunks != null ? `${summary.chunks}개 청크` : null,
          (summary.dimension ?? summary.vector_dimension) != null ? `${summary.dimension ?? summary.vector_dimension}차원` : null,
          summary.norm != null ? `벡터 크기 ${summary.norm}` : null,
          summary.hits != null ? `검색 결과 ${summary.hits}개` : null,
          summary.included != null ? `근거 ${summary.included}개 · 제외 ${summary.excluded}개 · ${summary.tokens} 토큰` : null,
          summary.messages != null ? `메시지 ${summary.messages}개 · 인용 라벨 ${summary.citations}개` : null,
          summary.detected_models?.length ? `대상 모델 ${summary.detected_models.join(", ")}` : null,
          summary.model,
          summary.input_tokens != null ? `입력 ${summary.input_tokens} · 출력 ${summary.output_tokens} 토큰` : null,
          summary.status ? statusLabel(summary.status) : null,
          summary.validation_enabled === false || summary.skipped ? "사용 안 함" : null,
        ].filter(Boolean).join(" · ")}</p>
        {summary.notes?.length > 0 && <ul className="model-notes" aria-label="모델 응답 메모">{friendlyNotes(summary.notes).map((note, i) => <li key={i}>{note}</li>)}</ul>}
        {summary.input_text && <div className="form-stack">
          <strong>임베딩 입력 텍스트</strong>
          <pre className="code-box">{summary.input_text}</pre>
        </div>}
        {summary.query_tokens?.length > 0 && <div className="kv-row">
          <span>BM25 검색어</span><span>{summary.query_tokens.join(" · ")}</span>
        </div>}
        <div className="actions">
          {artifact && result.rows.length > 0 && <ArtifactLink path={artifact} row={result.pdf?.artifact_row ?? offset + 1}
            label={summary.pages ? "PDF 추출물 보기" : "벡터 행 보기"} />}
          {result.trace_id && <a className="btn btn-sm" href={href("traces", { trace: result.trace_id })}>실행 기록 보기</a>}
        </div>
        <WorkResultBody stage={stage} result={result} offset={offset} source={source} />
      </div> : <p className="empty">아직 실행하지 않았어요.</p>}
    </article>
  );
}

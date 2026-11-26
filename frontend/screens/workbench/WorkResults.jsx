import { friendlyNotes } from "../../lib/model-notes.js";
import { EmbeddingLearning } from "../../components/EmbeddingLearning.jsx";
import { useEffect, useRef, useState } from "react";
import { href } from "../../lib/router.js";
import { fmtRatio, fmtTime, displayIdentity } from "../../lib/format.js";
import { statusLabel } from "../../lib/labels.js";
import { sourcePageLabel } from "../../lib/source-pages.js";
import { ArtifactLink, FigureThumbnails, PdfLink, PdfSourceLinks, VectorLink } from "../../components/previews.jsx";
import { LoadState } from "../../components/ui.jsx";
import { StageViews } from "./StageViews.jsx";
import { useResultRows } from "./use-result-rows.js";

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
  if (typeof row === "number") return <li className="mono">{position + 1}번째 값  {row.toFixed(6)}</li>;
  if (row.role) {
    const roles = { system: "시스템 지시문", user: "사용자 메시지", assistant: "어시스턴트 메시지" };
    return <li><strong>{roles[row.role] || row.role}</strong><pre className="code-box">{row.content}</pre></li>;
  }
  const title = [row.level, row.section_title || row.source_file || `문서 조각 ${position + 1}`].filter(Boolean).join("  ");
  const metrics = [
    row.token_count != null ? `${row.token_count}토큰` : null,
    row.applicable_models?.join(", "),
    row.exists_in_context === false ? "문맥에 없는 인용" : null,
    row.page_matches === false ? "쪽 번호 불일치" : null,
    row.model_applicable === false ? "질문 모델과 불일치" : null,
  ].filter(Boolean);
  return (
    <li ref={itemRef} className="work-row" tabIndex={-1}>
      <strong>{row.rank ? `${row.rank}위  ` : ""}{title}</strong>
      {(row.score ?? row.rrf_score ?? row.rerank_score) != null && <p className="small">점수 {Number(row.score ?? row.rrf_score ?? row.rerank_score).toFixed(4)}</p>}
      {metrics.length > 0 && <p className="small faint">{metrics.join("  ")}</p>}
      <PdfSourceLinks source={row} passage={row.text} />
      {row.text && <pre className="code-box">{row.text}</pre>}
      {row.notes?.length > 0 && <p className="note">{row.notes.join("  ")}</p>}
    </li>
  );
}

function ParsedViews({ enabled, children, ...props }) {
  return enabled ? <StageViews label="추출 결과 보기" {...props}>{children}</StageViews> : children;
}

export function ParsedPage({ result, source, scrollContent = false, views = false }) {
  const [view, setView] = useState("text");
  const { page, text } = result.pdf;
  const { images = [], tables = [], links = [] } = result.rows[0] || {};
  const items = [{ key: "text", label: "추출 텍스트" }, ...(tables.length ? [{ key: "tables", label: `표 ${tables.length}` }] : []), ...(images.length ? [{ key: "images", label: `그림 ${images.length}` }] : []), ...(links.length ? [{ key: "links", label: `내부 링크 ${links.length}` }] : [])];
  const active = items.some(item => item.key === view) ? view : "text";
  const scrollProps = scrollContent ? { tabIndex: 0, role: "region", "aria-label": "추출 텍스트와 세부 결과" } : {};
  return (
    <section className="work-preview-columns">
      <PdfFigure pdf={result.pdf} source={source} />
      <div className="form-stack work-parsed-pane">
        {!views && <h3>추출 텍스트</h3>}
        <ParsedViews enabled={views} items={items} value={active} onChange={setView}>
        <div className="form-stack work-parsed-content" {...scrollProps}>
          {(!views || active === "text") && <pre className="code-box work-preview-text" tabIndex={scrollContent ? undefined : 0}>{text || "(추출된 텍스트 없음)"}</pre>}
          {images.length > 0 && (!views || active === "images") && <section className="work-extract" aria-label="추출된 그림"><h4 className="sub-label">추출된 그림 {images.length}개</h4>
            <div className="pdf-extracted-gallery"><FigureThumbnails images={images} file={source.filename} page={page} /></div>
          </section>}
          {tables.length > 0 && (!views || active === "tables") && <section className="work-extract" aria-label="추출된 표"><h4 className="sub-label">추출된 표 {tables.length}개</h4>
            {tables.map((table, i) => <div key={i} className="work-preview-scroll">
              <table className="data-table"><caption>표 {i + 1}</caption>
                <tbody>{table.rows.map((row, j) => <tr key={j}>{row.map((value, k) => <td key={k}>{value}</td>)}</tr>)}</tbody>
              </table>
            </div>)}
          </section>}
          {links.length > 0 && (!views || active === "links") && <section className="work-extract" aria-label="PDF 내부 링크"><h4 className="sub-label">PDF 내부 링크 {links.length}개</h4>
            <ul className="rows">{links.map((link, i) => <li key={i}>
              <button type="button" className="link-btn" onClick={() => source.goTo(link.target_page)}>
                {link.text || "내부 링크"}  PDF {link.target_page}쪽
              </button>
            </li>)}</ul>
          </section>}
        </div>
        </ParsedViews>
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
              data-tip={`${name} ${index + 1}  ${row.text.length}자  문자 ${row.char_start}–${row.char_end}`}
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

export function EmbeddingAnalysis({ result }) {
  return <div className="form-stack">
    <EmbeddingLearning result={result} />
    <SimilarityTable labels={result.rows.map(row => `${row.vector_row}행`)} similarity={result.similarity} />
  </div>;
}

function MoreResultRows({ paging, rootRef }) {
  const sentinel = useRef(null);
  useEffect(() => {
    if (!paging?.more || paging.busy || paging.error || !sentinel.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) paging.load();
    }, {root:rootRef?.current || null, rootMargin:'0px 0px 80px 0px'});
    observer.observe(sentinel.current);
    return () => observer.disconnect();
  }, [paging?.more, paging?.busy, paging?.error, paging?.load, rootRef]);
  if (!paging) return null;
  return <div className="work-result-sentinel" ref={sentinel}>
    <LoadState loading={paging.busy} error={paging.error} retry={paging.load}>결과를 불러오는 중입니다.</LoadState>
  </div>;
}

function ResultPicker({ rows, total, selected, select, paging, vectors = false }) {
  const list = useRef(null);
  return <section className="work-result-selection">
    <h3>{vectors ? '벡터 목록' : '결과 목록'} <span className="small faint">{total}개</span></h3>
    <div className="work-result-picker" ref={list}>
      <ol aria-label={vectors ? '벡터 목록' : '단계 결과 목록'}>{rows.map((item, i) => {
        const chunk = item.chunk || item;
        const title = vectors ? `벡터 ${item.vector_row}행` : item.rank ? `${item.rank}위` : item.role || `${i + 1}번째`;
        return <li key={i}><button type="button" aria-pressed={i === selected} onClick={() => select(i)}>
          <strong>{title}  {chunk.section_title || chunk.source_file || ''}</strong>
          {sourcePageLabel(chunk) && <span>{sourcePageLabel(chunk)}</span>}
        </button></li>;
      })}</ol>
      <MoreResultRows paging={paging} rootRef={list} />
    </div>
  </section>;
}

function EmbeddingRows({ result, paging }) {
  const [selected, select] = useState(0);
  const row = result.rows[selected] || result.rows[0];
  if (!row) return <p className="empty">저장된 벡터가 없습니다.</p>;
  const chunk = row.chunk || row;
  return <div className="work-vector-result form-stack">
    <ResultPicker rows={result.rows} total={result.total} selected={result.rows[selected] ? selected : 0} select={select} paging={paging} vectors />
    <PdfSourceLinks source={chunk} />
    <section className="work-output-section"><h3>조각 원문</h3><pre className="code-box" tabIndex={0}>{chunk.text}</pre></section>
    <section className="work-output-section"><h3>모델에 보낸 텍스트</h3>
      {row.search_text && row.search_text !== chunk.text ? <pre className="code-box" tabIndex={0}>{row.search_text}</pre> : <p>조각 원문과 동일한 텍스트를 사용했습니다.</p>}
    </section>
    <section className="work-output-section"><h3>변환된 벡터</h3>
      <p>{row.dim}차원, 벡터 크기 {fmtRatio(row.norm)}</p>
      <pre className="code-box" aria-label="벡터 앞 8개 값">{row.head?.map(value => Number(value).toFixed(6)).join('  ')}</pre>
      <VectorLink indexVersion={row.index_version || result.index_version} row={row.vector_row} />
    </section>
  </div>;
}

function ResultEntries({ result, offset, paging }) {
  const [selected, select] = useState(0);
  const rows = result.rows || [];
  const row = rows[selected] ?? rows[0];
  if (row == null) return null;
  return <div className="form-stack">
    {(rows.length > 1 || paging?.more) && <ResultPicker rows={rows} total={result.total} selected={rows[selected] != null ? selected : 0} select={select} paging={paging} />}
    <ol className="rows work-result-rows"><ResultRow row={row.chunk ? {...row.chunk, ...row} : row} position={offset + selected} /></ol>
  </div>;
}

function WorkResultBody({ stage, result, offset = 0, source, paging }) {
  if (stage === 'parse' && result.pdf) return <ParsedPage key={`${result.pdf.filename}:${result.pdf.page}`} result={result} source={source} views />;
  if (stage === 'chunking' && result.pdf) return <><ChunkPage result={result} source={source} /><MoreResultRows paging={paging} /></>;
  if (stage === 'embed') return <EmbeddingRows result={result} paging={paging} key={result.attempt_id || offset} />;
  return <div className="form-stack">
    {result.query && <dl className="work-facts"><div><dt>원래 질문</dt><dd>{result.query.raw_question}</dd></div><div><dt>처리한 질문</dt><dd>{result.query.normalized}</dd></div></dl>}
    {result.summary?.input_text && <section className="work-output-section"><h3>변환 입력</h3><pre className="code-box">{result.summary.input_text}</pre></section>}
    <ResultEntries result={result} offset={offset} paging={paging} key={result.attempt_id || offset} />
    {result.excluded?.length > 0 && <p className="small faint">제외된 근거 {result.excluded.length}개</p>}
  </div>;
}

export function WorkResultPanel({ stage, result:initial, label, offset, source, loadRows }) {
  const paging = useResultRows(initial, ['parse','generation'].includes(stage) ? null : loadRows);
  const result = paging.data;
  const summary = result?.summary;
  if (!summary) return <p className="empty">아직 실행 결과가 없습니다.</p>;
  if (stage === 'generation') return <article className="generated-answer">
    {label && <p className="small faint">{label}</p>}
    {result.question && <p className="answer-question"><strong>질문</strong> {result.question}</p>}
    <p className="comparison-answer">{summary.answer?.trim() || '답변 본문이 비어 있습니다. 출력 한도를 확인하세요.'}</p>
    {result.citations?.length > 0 && <section aria-label="답의 근거 쪽수"><h3 className="sub-label">근거</h3>
      <ul className="answer-sources">{result.citations.map((citation, i) => <li key={i}><PdfSourceLinks source={citation} citation /></li>)}</ul>
    </section>}
  </article>;
  const facts = [
    stage === 'parse' && summary.pages != null && ['전체 처리 범위', `${summary.pages.toLocaleString('ko')}쪽`],
    stage === 'parse' && result.pdf && ['선택한 문서', `${result.pdf.page_count}쪽 중 ${result.pdf.page}쪽`],
    summary.chunks != null && ['전체 조각', summary.chunks.toLocaleString('ko')],
    stage === 'embed' && ['벡터', `${result.total.toLocaleString('ko')}개`],
    (summary.dimension ?? summary.vector_dimension ?? (stage === 'embed' ? result.rows[0]?.dim : null)) != null && ['차원', summary.dimension ?? summary.vector_dimension ?? result.rows[0]?.dim],
    summary.hits != null && ['검색 결과', `${summary.hits}개`],
    summary.included != null && ['채택한 근거', `${summary.included}개`],
    summary.tokens != null && ['토큰', summary.tokens],
    summary.messages != null && ['메시지', `${summary.messages}개`],
    summary.status && ['확인 상태', statusLabel(summary.status)],
  ].filter(Boolean);
  return <article className={label ? 'work-arm' : undefined}>
    {label && <h3>{label}</h3>}
    {facts.length > 0 && <dl className="work-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>}
    <WorkResultBody {...{ stage, result, offset, source, paging }} />
  </article>;
}

export function WorkExecutionInfo({ result }) {
  if (!result) return <p className="empty">실행된 결과를 선택하면 실행 정보를 볼 수 있습니다.</p>;
  const artifact = result.pdf?.artifact || result.summary?.artifact;
  return <div className="form-stack work-execution-info">
    {result.completed_at && <p>실행 완료 {fmtTime(result.completed_at)}</p>}
    {result.trace_id && <a href={href('traces', {trace:result.trace_id})}>실행 기록 보기</a>}
    {artifact && <ArtifactLink path={artifact} row={result.pdf?.artifact_row || 1} label="저장된 추출물 보기" />}
    {result.summary?.notes?.length > 0 && <ul>{friendlyNotes(result.summary.notes).map((note, i) => <li key={i}>{note}</li>)}</ul>}
    <section className="work-output-section"><h3>결과를 만든 설정</h3><pre className="code-box" tabIndex={0}>{JSON.stringify(result.config, displayIdentity, 2)}</pre></section>
    <section className="work-output-section"><h3>실행 요약</h3><pre className="code-box" tabIndex={0}>{JSON.stringify(result.summary, displayIdentity, 2)}</pre></section>
  </div>;
}

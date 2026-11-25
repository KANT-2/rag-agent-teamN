import { Field, TextInput } from "./form.jsx";
/**
 * 미리보기 대화상자 (PDF 쪽·벡터 행·산출물·그림)와 그것을 여는 링크.
 * 링크는 새 탭으로도 열 수 있도록 실제 주소(href)를 갖고, 그냥 누르면 대화상자로 연다.
 */
import { createContext, useContext, useEffect, useState } from "react";

import { api, documentPagePath, useSession } from "../lib/api.js";
import { displayIdentity, fmtCount } from "../lib/format.js";
import { sourcePages, sourcePageLabel, sourcePrintedPages } from "../lib/source-pages.js";
import { useAsync } from "../lib/hooks.js";
import { BASIS_LABELS, methodLabel } from "../lib/labels.js";
import { href, navigate } from "../lib/router.js";
import { Modal } from "./Modal.jsx";
import { Row, Status, Tag } from "./ui.jsx";

const PreviewContext = createContext(() => {});

/** const preview = usePreview(); preview({ kind: "pdf", file, page, passage }) */
const usePreview = () => useContext(PreviewContext);

export function PreviewProvider({ children }) {
  const [stack, setStack] = useState([]);
  const session = useSession();
  const restricted = session.authentication_required && !session.google_user;
  const open = (item) => setStack((prior) => [...prior, item]);
  const close = () => setStack((prior) => prior.slice(0, -1));
  const closeAll = () => setStack([]);
  useEffect(() => { if (restricted) closeAll(); }, [restricted]);
  return (
    <PreviewContext.Provider value={open}>
      {children}
      {!restricted && stack.map((item, i) => {
        const key = `${i}-${item.kind}`;
        if (item.kind === "pdf") return <PdfPagePreview key={key} {...item} onClose={close} onNavigate={closeAll} />;
        if (item.kind === "vector") return <VectorPreview key={key} {...item} onClose={close} />;
        if (item.kind === "artifact") return <ArtifactPreview key={key} {...item} onClose={close} onNavigate={closeAll} />;
        if (item.kind === "figure") return <Modal key={key} open onClose={close} title={item.label} subtitle={`${item.file} · PDF ${item.page}쪽`}>
          <img className="pdf-figure-image" alt={item.label} src={item.image.data_url} />
        </Modal>;
        return null;
      })}
    </PreviewContext.Provider>
  );
}

/** 새 탭으로 열면 href 로, 그냥 누르면 onOpen 으로 */
function PreviewLink({ to, label, onOpen }) {
  return (
    <a href={to} className="prov-link" aria-haspopup="dialog" onClick={(event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      onOpen();
    }}>{label}</a>
  );
}

export function PdfLink({ file, page, passage = "", label = null, saved = null }) {
  const preview = usePreview();
  return <PreviewLink to={href("pdf", { doc: file, page })} label={label || `PDF ${page}쪽 보기`}
                      onOpen={() => preview({ kind: "pdf", file, page, passage, saved })} />;
}

/** Show every source page; a resolved citation takes precedence over its broader context. */
export function PdfSourceLinks({ source, passage = "", pdfSource = null, citation }) {
  const options = { citation };
  const pages = sourcePages(source, options);
  const label = sourcePageLabel(source, options);
  const printed = sourcePrintedPages(source, options);
  if (!label) return null;
  // A whole merged chunk is not an excerpt from each individual page.
  const excerpt = sourcePages(source, { citation: false }).length === 1 ? passage : "";
  return <span className="prov-links">
    <span className="small faint">{label}{printed.length > 0 ? ` · 인쇄 ${printed.join(", ")}쪽` : ""}</span>
    {source?.source_file && pages.map((page) => pdfSource
      ? <a key={page} className="prov-link" href={href("pdf", { kind: pdfSource.kind, version: pdfSource.record_id, page,
        doc: pdfSource.kind === "work" ? source.source_file : null })}>PDF {page}쪽 보기</a>
      : <PdfLink key={page} file={source.source_file} page={page} passage={excerpt} />)}
  </span>;
}

export function VectorLink({ indexVersion, row }) {
  const preview = usePreview();
  return <PreviewLink to={href("artifacts", { path: `indexes/${indexVersion}/vectors.npy`, row: row + 1 })}
                      label={`벡터 ${row}행 보기`} onOpen={() => preview({ kind: "vector", indexVersion, row })} />;
}

export function ArtifactLink({ path, label, row = 1, ...options }) {
  const preview = usePreview();
  return <PreviewLink to={href("artifacts", { path, row: row > 1 ? row : null })} label={label}
                      onOpen={() => preview({ kind: "artifact", path, row, ...options })} />;
}

/** PDF 에서 뽑은 그림 목록. 누르면 크게 본다. */
export function FigureThumbnails({ images, file, page }) {
  const preview = usePreview();
  return images.map((image, i) => {
    const caption = image.table_cell?.description;
    const label = caption || `${image.kind === "figure" ? "전체 그림" : "추출된 그림"} ${i + 1}`;
    return (
      <figure key={i}>
        <button type="button" className="pdf-figure-thumb" aria-label={`${label} 크게 보기`}
                onClick={() => preview({ kind: "figure", image, label, file, page })}>
          <img alt="" src={image.data_url} decoding="async" loading="lazy" />
        </button>
        {caption && <figcaption>{caption}</figcaption>}
      </figure>
    );
  });
}

/** 검색 결과 한 건의 출처 줄: 벡터 행 · 문자 위치 · 적용 모델(근거) · PDF/벡터 바로가기 */
export function ProvenanceLine({ hit, indexVersion, pdfSource }) {
  const models = (hit.applicable_models || hit.models || []).join(", ");
  const bits = [
    hit.vector_row != null ? `벡터 #${hit.vector_row}` : null,
    hit.char_start != null ? `문자 ${fmtCount(hit.char_start)}–${fmtCount(hit.char_end)}` : null,
    models ? `모델 ${models}` : null,
    hit.model_scope_basis ? `근거: ${BASIS_LABELS[hit.model_scope_basis] || hit.model_scope_basis}` : null,
  ].filter(Boolean);
  return (
    <div className="prov-line">
      <span data-tip={hit.section_path?.length ? hit.section_path.join(" > ") : undefined}>
        {bits.join(" · ")}
      </span>
      <span className="prov-links">
        <PdfSourceLinks source={hit} passage={hit.text} pdfSource={pdfSource} />
        {indexVersion && hit.vector_row != null && <VectorLink indexVersion={indexVersion} row={hit.vector_row} />}
      </span>
    </div>
  );
}

/** 검색 결과 한 줄 (순위·섹션·점수 막대·본문). tags: 행 위에 붙일 표시 (예: '문맥에 선택됨') */
function HitRow({ hit, maxScore, showMethod = false, indexVersion = null, pdfSource = null, tags = [] }) {
  const score = Number(hit.score);
  const page = sourcePageLabel(hit);
  const meta = [hit.source_file, page, showMethod ? methodLabel(hit.retrieval_method) : null].filter(Boolean).join(" · ");
  return (
    <Row rank={hit.rank} title={hit.section_title || page || hit.chunk_id} tip={`${hit.section_title || ""}\n${hit.chunk_id}`}
         aside={<span className="mono small">{score.toFixed(4)}</span>}
         meta={meta}
         extra={(
           <>
             {tags.length > 0 && <div className="actions">{tags.map((t) => <Tag key={t} className="tag-ok">{t}</Tag>)}</div>}
             <ProvenanceLine hit={hit} indexVersion={indexVersion} pdfSource={pdfSource} />
           </>
         )}
         bar={{ pct: maxScore > 0 ? score / maxScore * 100 : 0,
           tip: `점수 ${score.toFixed(4)} (1위 대비 ${maxScore > 0 ? Math.round(score / maxScore * 100) : 0}%)` }}
         body={hit.text} />
  );
}

/** 검색 결과 목록. 검색 방식이 섞여 있을 때만 행마다 방식을 보여 준다. */
export function HitList({ hits, indexVersion = null, pdfSources = {}, tagsFor = () => [], className = "rows" }) {
  const maxScore = Math.max(0, ...hits.map((h) => Number(h.score) || 0));
  const mixed = new Set(hits.map((h) => h.retrieval_method)).size > 1;
  return (
    <ol className={className}>
      {hits.map((hit) => <HitRow key={`${hit.rank}-${hit.chunk_id}`} hit={hit} maxScore={maxScore} showMethod={mixed}
                                 indexVersion={indexVersion} tags={tagsFor(hit)}
                                 pdfSource={Object.hasOwn(pdfSources, hit.source_file) ? pdfSources[hit.source_file] : null} />)}
    </ol>
  );
}

// ---------------------------------------------------------------------------
// 대화상자
// ---------------------------------------------------------------------------
function PdfPagePreview({ file, page, passage, saved = null, onClose, onNavigate }) {
  const path = file && page ? documentPagePath(file, page) : null;
  const { data, error, loading } = useAsync(
    (signal) => api(path, { signal, query: { include_image: false, include_metadata: false } }),
    [path], { enabled: Boolean(path && !saved), keep: false });
  const printed = saved ? saved.printedPage : data?.page?.printed_page;
  const meta = [file, printed ? `인쇄 ${printed}쪽` : null, saved ? "저장된 추출 결과" : null].filter(Boolean).join(" · ");
  const text = saved ? (saved.text || "(추출된 텍스트 없음)") : (data?.page?.text || data?.page?.raw_text || "");
  const image = saved ? saved.image : path && `/api${path}/image`;
  return (
    <Modal id="pg-citation-preview" open onClose={onClose} title={page ? `PDF ${page}쪽` : "인용 근거"} subtitle={meta}
           actions={file && page ? (
             <button type="button" className="btn btn-sm" onClick={() => { onNavigate(); navigate(href("pdf", { doc: file, page })); }}>
               PDF 분석 열기
             </button>
           ) : null}>
      {passage && <blockquote className="citation-passage">{passage}</blockquote>}
      <Status error={error} loading={loading}>{!path ? "출처 쪽 정보가 없습니다." : loading && "추출 텍스트를 불러오는 중"}</Status>
      <div className="pdf-split-view">
        <figure className="pdf-pane">
          <figcaption className="pane-label">PDF 페이지</figcaption>
          {image && <img className="pdf-img" alt="PDF 원본 페이지" src={image} />}
        </figure>
        <figure className="pdf-pane">
          <figcaption className="pane-label">추출 텍스트</figcaption>
          <pre id="pg-cite-text" className="code-box tall">{text}</pre>
        </figure>
      </div>
    </Modal>
  );
}

/** 벡터 행 한 개가 어느 청크·문서·위치에서 왔는지 */
export function VectorFacts({ provenance }) {
  const c = provenance.chunk;
  const rows = [
    ["벡터 행", `${provenance.vector_row} (0부터) · ${provenance.dim}차원 · 벡터 크기 ${provenance.norm}`],
    ["청크", c.chunk_id],
    ["문서", c.source_file],
    ["PDF 쪽", `${c.pdf_pages.join(", ")} (인쇄 ${c.printed_pages.join(", ") || "-"})`],
    ["섹션", c.section_path?.length ? c.section_path.join(" > ") : "-"],
    ["문자 위치", `${fmtCount(c.char_start)}–${fmtCount(c.char_end)}`],
    ["적용 모델", `${c.applicable_models?.join(", ") || "전체"} · ${BASIS_LABELS[c.model_scope_basis] || c.model_scope_basis}`],
    ["임베딩", [provenance.embed.provider, provenance.embed.model].filter(Boolean).join(" · ") || "-"],
  ];
  return (
    <dl className="facts">
      {rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}
    </dl>
  );
}

function VectorPreview({ indexVersion, row, onClose }) {
  const path = `indexes/${indexVersion}/vectors.npy`;
  const { data, error, loading } = useAsync((signal) => Promise.all([
    api(`/indexes/${encodeURIComponent(indexVersion)}/vectors/${row}`, { signal }),
    api("/artifacts/item", { query: { path, row: row + 1 }, signal }),
  ]), [indexVersion, row]);
  const [provenance, item] = data || [];
  const source = provenance?.chunk;
  return (
    <Modal open onClose={onClose} title={`벡터 ${row}행`} subtitle={indexVersion}>
      <Status error={error} loading={loading}>{loading ? "벡터와 출처를 불러오는 중입니다." : ""}</Status>
      {provenance && (
        <div className="vector-preview-data">
          <div className="block-head">
            <h3>색인에 사용한 청크</h3>
            <PdfSourceLinks source={source} passage={source.text} />
          </div>
          <VectorFacts provenance={provenance} />
          <pre className="code-box" tabIndex={0}>{provenance.search_text}</pre>
          <details className="details-block" open>
            <summary>벡터 값 · {provenance.dim}차원</summary>
            <pre className="code-box vector-values" tabIndex={0}>{JSON.stringify(item?.data || [], null, 2)}</pre>
          </details>
        </div>
      )}
    </Modal>
  );
}

/** 산출물 본문 중 사람이 읽을 부분 (질문·답변·원문·오류) */
export function synopsisLines(data) {
  if (!data || Array.isArray(data) || typeof data !== "object") return [];
  return [["질문", data.question], ["답변", data.final_answer || data.answer || data.generation?.answer],
    ["원문", data.text], ["실행 오류", data.error]].filter(([, text]) => typeof text === "string" && text);
}

export function Synopsis({ data, className = "artifact-preview-summary" }) {
  const lines = synopsisLines(data);
  if (!lines.length) return null;
  return (
    <div className={className}>
      {lines.map(([label, text]) => <div key={label}><h3>{label}</h3><p>{text}</p></div>)}
    </div>
  );
}

export async function downloadArtifact(path) {
  const blob = await api("/artifacts/download", { query: { path }, as: "blob" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = path.split("/").pop();
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

/** 산출물 한 행. item 을 주면 서버에서 받지 않고 그것을 보여 준다. selected: 강조할 청크 ID */
function ArtifactPreview({ path, row: firstRow = 1, title = null, item: given = null, selected = null, onClose, onNavigate }) {
  const [row, setRow] = useState(firstRow);
  const [downloadError, setDownloadError] = useState(null);
  const { data: item, error, loading } = useAsync(
    (signal) => (given ? Promise.resolve(given) : api("/artifacts/item", { query: { path, row }, signal })), [path, row]);
  const data = item?.data;
  const pages = sourcePages(data);
  const page = pages.length === 1 ? pages[0] : null;
  const hits = Array.isArray(data?.retrieval) ? data.retrieval : null;
  const context = data?.context;
  const evidence = new Set((Array.isArray(context) ? context : context?.included || []).map((c) => c.chunk_id));
  return (
    <Modal id="artifact-preview" open onClose={onClose} title={title || path.split("/").pop()} subtitle={path}
           actions={item && !given ? (
             <button type="button" className="btn btn-sm"
                     onClick={() => downloadArtifact(path).catch(setDownloadError)}>다운로드</button>
           ) : null}>
      <Status error={error || downloadError} loading={loading}>{loading ? "산출물을 불러오는 중입니다." : ""}</Status>
      {item?.rows > 0 && <RowJump key={row} row={row} rows={item.rows} onJump={setRow} />}
      {item && (
        <div className="artifact-preview-content">
          <Synopsis data={data} />
          {data?.source_file && <div className="actions"><PdfSourceLinks source={data} passage={data.text} /></div>}
          {data?.source_file && page && data.images?.length > 0 && (
            <div className="pdf-extracted-gallery"><FigureThumbnails images={data.images} file={data.source_file} page={page} /></div>
          )}
          {hits && (
            <>
              <h3 className="sub-label">검색 순위 · {hits.length}개</h3>
              <HitList hits={hits} indexVersion={data.index_version} tagsFor={(hit) => [
                selected?.has(hit.chunk_id) ? "미리 본 청크" : null, evidence.has(hit.chunk_id) ? "문맥에 선택됨" : null,
              ].filter(Boolean)} />
            </>
          )}
          {data?.trace_id && data?.run_id && (
            <div className="actions">
              <a className="prov-link" href={href("traces", { trace: data.trace_id })} onClick={onNavigate}>Trace 상세 화면</a>
            </div>
          )}
          <RawData data={data} open={!hits && !synopsisLines(data).length} />
        </div>
      )}
    </Modal>
  );
}

/** JSONL·NPY 산출물의 행 번호로 이동 */
export function RowJump({ row, rows, onJump }) {
  const [value, setValue] = useState(String(row));
  return (
    <form className="inline-form row-form" onSubmit={(e) => { e.preventDefault(); onJump(Number(value)); }}>
      <Field label="행"><TextInput controlWidth="7rem" type="number" min="1" max={rows} step="1" required value={value}
                       onChange={(e) => setValue(e.target.value)} /></Field>
      <span className="small faint">총 {fmtCount(rows)}행</span>
      <button type="submit" className="btn btn-sm">이동</button>
    </form>
  );
}

/** 원본 JSON. 펼칠 때 문자열로 만든다 (큰 산출물에서 느려지지 않게). */
export function RawData({ data, open = false, summary = "원본 데이터" }) {
  const [shown, setShown] = useState(open);
  return (
    <details className="details-block" open={open} onToggle={(e) => setShown(e.currentTarget.open)}>
      <summary>{summary}</summary>
      {shown && <pre className="code-box tall" tabIndex={0}>{JSON.stringify(data, displayIdentity, 2)}</pre>}
    </details>
  );
}

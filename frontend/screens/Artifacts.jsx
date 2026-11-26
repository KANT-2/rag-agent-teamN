import { useSearchQuery } from '../lib/search.js';
import { SearchInput, NoSearchResults } from '../components/SearchInput.jsx';
import { Select, TextInput } from "../components/form.jsx";
import { useEffect, useRef, useState } from "react";
import { ArtifactLink, downloadArtifact, PdfLink, RawData, RowJump, Synopsis, synopsisLines, VectorFacts, VectorLink } from "../components/previews.jsx";
import { Button, Loading, ScreenTitle, SelectableList, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { sizeLabel } from "../lib/format.js";
import { useAction, useAsync, useCompactLayout } from "../lib/hooks.js";
import { setRouteParams, useRoute } from "../lib/router.js";

const CATEGORIES = {
  runs: "질문 실행", experiments: "실험 결과", traces: "실행 단계의 입력과 출력", indexes: "검색 색인과 문서 조각", parsed: "읽은 문서",
};
const PAGE_SIZE = 30;
const VECTOR_FILE = /^indexes\/([^/]+)\/(vectors\.npy|chunks\.jsonl|vector_manifest\.jsonl)$/;

function ArtifactDetail({ path, row, jump, reveal }) {
  const title = useRef(null);
  const compact = useCompactLayout();
  const item = useAsync((signal) => api("/artifacts/item", { query: { path, row }, signal }), [path, row], { keep: false });
  const vector = VECTOR_FILE.exec(path);
  const source = useAsync((signal) => api(`/indexes/${encodeURIComponent(vector[1])}/vectors/${row - 1}`, { signal }),
    [path, row], { enabled: Boolean(vector && item.data), keep: false });
  const [download, downloadState] = useAction(() => downloadArtifact(path));
  useEffect(() => {
    if (reveal && compact && item.data) {
      title.current?.focus({ preventScroll: true });
      title.current?.scrollIntoView({ block: "start" });
    }
  }, [item.data, reveal, compact]);
  const data = item.data;
  const provenance = source.data;
  return <Loading as="section" className="detail-pane" aria-label="산출물 내용" busy={item.loading}>
    <Status id="artifact-detail-status" error={item.error || downloadState.error} loading={item.loading}>
      {item.loading && "내용을 불러오는 중이에요."}
    </Status>
    {data && <div id="artifact-detail">
      <div className="detail-head with-aside">
        <div><h2 id="artifact-title" className="mono" tabIndex={-1} ref={title}>{CATEGORIES[data.path.split("/")[0]] || "저장한 결과"} · 내용 보기</h2>
          <p id="artifact-meta" className="mono small faint">{[data.format.toUpperCase(), data.dtype, data.shape?.join(" × ")].filter(Boolean).join(" · ")}</p></div>
        <Button id="download-artifact" className="btn btn-sm" busy={downloadState.busy} onClick={download}>다운로드</Button>
      </div>
      <details><summary>파일 경로 자세히</summary><code id="artifact-path">{data.path}</code></details>
      {data.rows > 0 && <RowJump key={row} row={row} rows={data.rows} onJump={jump} />}
      {vector && <section className="prov-card" aria-label="출처">
        <Status error={source.error} loading={source.loading}>{source.loading && "출처를 불러오는 중이에요."}</Status>
        {provenance && <VectorSource indexVersion={vector[1]} isVector={vector[2] === "vectors.npy"} source={provenance} />}
      </section>}
      <Synopsis data={data.data} />
      <RawData data={data.data} />
    </div>}
  </Loading>;
}

function VectorSource({ indexVersion, isVector, source }) {
  const chunk = source.chunk;
  return <>
    <div className="block-head">
      <h3 className="sub-label">{isVector ? "이 벡터의 출처" : "이 청크의 벡터와 출처"}</h3>
      <span className="prov-links">
        {chunk.pdf_pages?.[0] && <PdfLink file={chunk.source_file} page={chunk.pdf_pages[0]} passage={chunk.text} />}
        {isVector ? <ArtifactLink path={`indexes/${indexVersion}/chunks.jsonl`} label="청크 보기" title="색인에 사용한 청크" item={{ data: chunk }} />
          : <VectorLink indexVersion={indexVersion} row={source.vector_row} />}
      </span>
    </div>
    <VectorFacts provenance={source} />
    <div className="prov-vec"><span className="small faint">검색용 숫자 중 앞 8개</span> <span className="mono small">{source.head.map((x) => x.toFixed(4)).join("  ")}</span></div>
    <details className="details-block"><summary>임베딩에 넣은 텍스트</summary><pre className="code-box">{source.search_text}</pre></details>
  </>;
}

export function Artifacts({ active }) {
  const { params } = useRoute();
  const initial = params.get("path");
  const [category, setCategory] = useState(() => {
    const first = initial?.split("/")[0];
    return Object.hasOwn(CATEGORIES, first) ? first : "runs";
  });
  const search=useSearchQuery({active});
  const [offset, setOffset] = useState(0);
  const [path, setPath] = useState(initial);
  const [row, setRow] = useState(() => Math.max(1, Number(params.get("row")) || 1));
  const [reveal, setReveal] = useState(false);
  const list = useAsync((signal) => api("/artifacts", { query: { category, search:search.query, offset, limit: PAGE_SIZE + 1 }, signal }),
    [category, search.query, offset], { enabled: active });
  const visible = (list.data || []).slice(0, PAGE_SIZE);
  const current = path || visible[0]?.path;
  useEffect(()=>{setOffset(0);setPath(null);},[search.query]);
  const select = (item, line = 1, focus = false) => {
    setPath(item);
    setRow(line);
    setReveal(focus);
    setRouteParams({ path: item, row: line > 1 ? line : null });
  };
  const reset = () => { select(null); setOffset(0); };
  useEffect(() => {
    if (!active || !initial) return;
    const requestedCategory = initial.split("/")[0];
    if (Object.hasOwn(CATEGORIES, requestedCategory) && requestedCategory !== category) setCategory(requestedCategory);
    setPath(initial);
    setRow(Math.max(1, Number(params.get("row")) || 1));
  }, [active, initial, params.get("row")]);

  return <section id="view-artifacts" className="view-section">
    <header className="page-head"><div><ScreenTitle>만든 결과물</ScreenTitle><p>문서와 질문에서 만든 파일을 열고 내려받아요. 기술 정보는 자세히에서 확인해요.</p></div><Button className="btn btn-primary" onClick={list.reload}>목록 새로고침</Button></header>
    <div className="split">
      <section className="list-pane" aria-label="산출물 목록">
        <form className="filter keep" onSubmit={event=>{event.preventDefault();search.commit();}}>
          <label htmlFor="category" className="sr-only">유형</label>
          <Select id="category" value={category} onChange={(e) => { setCategory(e.target.value); reset(); }}>
            {Object.entries(CATEGORIES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <div className="query-bar small-bar"><label htmlFor="artifact-search" className="sr-only">문서나 결과 이름</label>
            <SearchInput compact id="artifact-search" search={search} placeholder="문서나 결과 이름" /><button className="btn">찾기</button></div>
        </form>
        <Status id="artifact-status" error={list.error} loading={list.loading}>
          {list.loading ? "목록을 불러오는 중이에요." : !visible.length && "조건에 맞는 산출물이 없어요."}
        </Status>
        <SelectableList label="산출물" current={current} onSelect={(item) => select(item, 1, true)}
          items={visible.map((item,i) => ({ key: item.path, label: item.title, meta: `${new Date(item.updated_at).toLocaleString("ko-KR",{timeZone:"Asia/Seoul"})} · ${item.format.toUpperCase()} · ${sizeLabel(item.byte_count)}` }))} />
        {(offset > 0 || list.data?.length > PAGE_SIZE) && <div className="pagination">
          <Button className="btn btn-quiet btn-sm" disabled={!offset} onClick={() => { select(null); setOffset(offset - PAGE_SIZE); }}>이전</Button>
          <span className="small faint">{offset / PAGE_SIZE + 1} 페이지</span>
          <Button className="btn btn-quiet btn-sm" disabled={!(list.data?.length > PAGE_SIZE)} onClick={() => { select(null); setOffset(offset + PAGE_SIZE); }}>다음</Button>
        </div>}
      </section>
      {current ? <ArtifactDetail key={current} path={current} row={row} reveal={reveal} jump={(line) => select(current, line)} />
        : search.query ? <section className="detail-pane"><NoSearchResults search={search}/></section> : <section className="detail-pane" aria-label="산출물 내용"><div className="artifact-empty"><h2>만든 결과를 여기서 다시 열어요</h2><p>문서를 읽거나 질문을 실행하면 원문·조각·실행 기록이 쌓여요.</p><a className="btn btn-primary" href="/rag-work">첫 결과 만들기</a></div></section>}
    </div>
  </section>;
}

import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ParamForm } from "../components/pipeline/ParamForm.jsx";
import { FigureThumbnails } from "../components/previews.jsx";
import { Button, Empty, Status } from "../components/ui.jsx";
import { api, documentPagePath } from "../lib/api.js";
import { useAction, useAsync, useCompactLayout, useMediaQuery } from "../lib/hooks.js";
import { newStep, operatorIndex } from "../lib/pipeline.js";
import { documents, operators } from "../lib/resources.js";
import { parseHash, setRouteParams, useRoute } from "../lib/router.js";
import { DocumentSelect, LabHeader, SaveSettingButton } from "./labs/LabControls.jsx";
import { LabVersions, openLabVersion, refreshLabVersions } from "./labs/LabVersions.jsx";
import { saveDataVersion } from "./labs/version-api.js";

const VIEWPORT_MARGIN = 160;
const MAX_PREVIEWS_IN_FLIGHT = 3;

function createPreviewQueue() {
  const waiting = [];
  let running = 0;
  function advance() {
    while (running < MAX_PREVIEWS_IN_FLIGHT && waiting.length) waiting.shift()();
  }
  return (load, signal) => new Promise((resolve, reject) => {
    waiting.push(() => {
      if (signal.aborted) {
        reject(signal.reason);
        return;
      }
      running += 1;
      Promise.resolve().then(load).then(resolve, reject).finally(() => {
        running -= 1;
        advance();
      });
    });
    advance();
  });
}

function PageImage({ filename, page }) {
  const [status, setStatus] = useState("loading");
  return <div className={`pdf-img-wrap ${status}`}>
    {status === "error" ? <p className="note">PDF 원본을 불러오지 못했습니다.</p> : (
      <img alt={`PDF ${page}쪽`} src={`/api${documentPagePath(filename, page)}/image`} decoding="async"
        onLoad={() => setStatus("")} onError={() => setStatus("error")} />
    )}
  </div>;
}

function PdfPageContent({ filename, page, parse, showText, visible, enqueuePreview }) {
  const [requestedParse, setRequestedParse] = useState(null);
  if (visible && showText && parse && requestedParse !== parse) setRequestedParse(parse);
  const load = useAsync((signal) => enqueuePreview(() => api("/labs/pdf", { method: "POST", signal,
    body: { filename, page, parse: requestedParse, save: false, include_image: false, include_metadata: false, include_links: false },
  }), signal), [filename, page, requestedParse], { enabled: Boolean(requestedParse && requestedParse === parse), keep: false });
  const info = load.data?.page;
  const images = load.data?.images || [];
  return <>
    <div className="pdf-page-head"><span className="pdf-page-no">p.{page}</span>
      <span className="pdf-page-info">{[info?.printed_page && `인쇄 ${info.printed_page}쪽`, info?.section_title].filter(Boolean).join(" · ")}</span></div>
    <div className="pdf-page-body">
      <PageImage filename={filename} page={page} />
      {showText && <div className="pdf-text"><div className="pdf-text-inner">
        {(load.loading || load.error) && <Status error={load.error} loading={load.loading}>{load.loading && "본문을 불러오는 중"}</Status>}
        {images.length > 0 && <details className="pdf-extracted-images details-block" open>
          <summary>추출된 그림 ({images.length})</summary>
          <div className="pdf-extracted-gallery"><FigureThumbnails images={images} file={filename} page={page} /></div>
        </details>}
        {info && <pre className="code-box" tabIndex={0} role="region" aria-label={`${page}쪽 추출 텍스트`}>{info.text || "(추출된 텍스트 없음)"}</pre>}
        {info?.tables?.length > 0 && <details className="pdf-extracted-tables details-block">
          <summary>추출된 표</summary><pre className="code-box">{JSON.stringify(info.tables, null, 2)}</pre>
        </details>}
      </div></div>}
    </div>
  </>;
}

const PdfPage = memo(function PdfPage({ page, visible, filename, parse, showText, enqueuePreview }) {
  const [visited, setVisited] = useState(visible);
  if (visible && !visited) setVisited(true);
  return <section className="pdf-page" data-page={page} aria-label={`${page}쪽`}>
    {visited ? <PdfPageContent {...{ filename, page, parse, showText, visible, enqueuePreview }} /> : <>
      <div className="pdf-page-head" />
      <div className="pdf-page-body"><div className="pdf-img-wrap" />{showText && <div className="pdf-text" />}</div>
    </>}
  </section>;
});

function PdfToc({ raw, title, page, open, setOpen, move }) {
  const list = useRef(null);
  const entries = useMemo(() => {
    const stack = [];
    return raw.map(([level, title, page], index) => {
      while (stack.length && stack.at(-1).level >= level) stack.pop();
      const item = { level, title, page, index, parents: stack.map((parent) => parent.index) };
      stack.push(item);
      return item;
    });
  }, [raw]);
  const min = Math.min(...entries.map((item) => item.level));
  const base = entries.filter((item) => item.level === min).length === 1 ? min + 1 : min;
  const selected = entries.findLast((item) => item.page > 0 && item.page <= page);
  const ancestors = new Set(selected?.parents || []);
  const openBranch = selected?.level > base ? selected.parents.at(-1) : selected?.index;
  useEffect(() => {
    if (!open) return;
    const item = list.current?.querySelector('[aria-current="true"]');
    if (!item) return;
    const nav = list.current;
    const rect = item.getBoundingClientRect();
    const bounds = nav.getBoundingClientRect();
    if (rect.top < bounds.top || rect.bottom > bounds.bottom) nav.scrollTop += rect.top - bounds.top - bounds.height / 3;
  }, [selected, open]);
  return <details id="pdf-toc-panel" className="toc-panel" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
    <summary className="toc-head"><span>목차</span><span className="small faint">{entries.length > 0 && `${entries.length}개 항목`}</span></summary>
    <p id="pdf-doc-meta" className="small faint toc-doc">{title}</p>
    <nav ref={list} id="pdf-toc-list" className="toc-tree" aria-label="PDF 목차">
      {entries.length ? <ul>{entries.map((item) => {
        const current = item === selected;
        const hasChildren = entries[item.index + 1]?.level > item.level;
        const show = item.level <= base || current || ancestors.has(item.index) || item.parents.includes(openBranch);
        return <li key={item.index} hidden={!show}>
          <button type="button" className={`toc-item${hasChildren ? " has-kids" : ""}${ancestors.has(item.index) ? " in-path open" : ""}`}
            aria-current={current ? "true" : undefined} disabled={item.page < 1} title={`${item.title} · ${item.page}쪽`}
            style={{ "--depth": Math.max(0, item.level - base) }} onClick={() => move(item.page, true)}>
            <span className="toc-title">{item.title}</span><span className="toc-page">{item.page > 0 ? item.page : ""}</span>
          </button>
        </li>;
      })}</ul> : <Empty>이 PDF에는 목차가 없습니다.</Empty>}
    </nav>
  </details>;
}

function PdfViewer({ filename, parse, document, targetPage, showText, active, onPage, tocOpen, setTocOpen, controller }) {
  const scroller = useRef(null);
  const [visible, setVisible] = useState(() => new Set([targetPage]));
  const [enqueuePreview] = useState(createPreviewQueue);
  const frame = useRef(0);
  const reduceMotion = useMediaQuery("(prefers-reduced-motion: reduce)");
  const total = document.page_count;
  const ratio = document.page_ratio;
  const pages = useMemo(() => Array.from({ length: total }, (_, index) => index + 1), [total]);
  const current = Math.max(1, Math.min(total, targetPage));
  const getPage = (page) => scroller.current?.children[page - 1];
  function move(page, smooth = false) {
    const target = getPage(page);
    if (!target || !scroller.current) return;
    const root = scroller.current;
    setVisible((prior) => prior.has(page) ? prior : new Set([...prior, page]));
    const near = Math.abs(current - page) <= 3;
    root.scrollTo({ top: target.offsetTop - root.firstElementChild.offsetTop, behavior: smooth && near && !reduceMotion ? "smooth" : "instant" });
  }
  useLayoutEffect(() => {
    if (!active) return;
    controller.current = move;
    move(current);
    return () => { controller.current = null; };
  }, [active, total, ratio, reduceMotion, showText]);

  useEffect(() => {
    if (!active) return;
    const root = scroller.current;
    const observer = new IntersectionObserver((entries) => {
      setVisible((prior) => {
        if (entries.every(({ target, isIntersecting }) => prior.has(Number(target.dataset.page)) === isIntersecting)) return prior;
        const next = new Set(prior);
        for (const item of entries) {
          const page = Number(item.target.dataset.page);
          if (item.isIntersecting) next.add(page);
          else next.delete(page);
        }
        return next;
      });
    }, { root, rootMargin: `${VIEWPORT_MARGIN}px 0px` });
    for (const child of root.children) observer.observe(child);
    return () => { observer.disconnect(); cancelAnimationFrame(frame.current); };
  }, [total, active]);

  const updatePage = () => {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      const root = scroller.current;
      if (!active || !root?.clientHeight) return;
      const marker = root.scrollTop + root.clientHeight * 0.3;
      let lo = 1;
      let hi = total;
      while (lo < hi) {
        const middle = Math.ceil((lo + hi) / 2);
        if (getPage(middle).offsetTop <= marker) lo = middle;
        else hi = middle - 1;
      }
      onPage(lo, false);
    });
  };
  const rows = useMemo(() => pages.map((page) => <PdfPage key={page} page={page}
    filename={filename} parse={parse} visible={active && visible.has(page)} showText={showText}
    enqueuePreview={enqueuePreview} />), [pages, filename, parse, active, visible, showText, enqueuePreview]);
  return <div id="pdf-result" className={showText ? "pdf-viewer" : "pdf-viewer no-text"}>
    <PdfToc raw={document.toc || []} title={document.title || filename} open={tocOpen} setOpen={setTocOpen}
      page={current} move={(page, smooth) => { onPage(page); move(page, smooth); }} />
    <div ref={scroller} id="pdf-scroll" className="pdf-scroll" tabIndex={0}
      style={{ "--ratio": ratio }} aria-label="PDF 페이지 (스크롤)" onScroll={updatePage}>
      {rows}
    </div>
  </div>;
}

export function Pdf({ active }) {
  const { params } = useRoute();
  const { data: documentList, error: documentError } = documents.use();
  const files = documentList || [];
  const { data: catalog, error: catalogError } = operators.use();
  const ops = operatorIndex(catalog);
  const compact = useCompactLayout();
  const [selection, setSelection] = useState("");
  const [seed, setSeed] = useState(null);
  const [tocOpen, setTocOpen] = useState(!compact);
  const [page, setPage] = useState(1);
  const [inputPage, setInputPage] = useState("1");
  const [showText, setShowText] = useState(true);
  const [draft, setDraft] = useState(null);
  const [inputError, setInputError] = useState(null);
  const scroll = useRef(null);
  const ownRoute = useRef("");
  const initialParser = ops.info("parse", "pymupdf") || ops.forSlot("parse")[0];
  const initialParse = useMemo(() => {
    if (!initialParser) return null;
    const parse = newStep(operatorIndex({ operators: [initialParser] }), "parse", initialParser.name);
    if ("extract_images" in parse.params) parse.params.extract_images = false;
    return parse;
  }, [initialParser]);
  const parse = draft || initialParse;
  const targetFile = params.get("doc");
  const targetPage = params.get("page");
  const linked = active && targetFile && (!documentList || files.includes(targetFile));
  const filename = linked ? targetFile : files.includes(selection) ? selection : files[0] || "";
  const requested = useRef(1);
  const routePage = Number(targetPage);
  const nextPage = targetPage ? (Number.isSafeInteger(routePage) && routePage > 0 ? routePage : 1) : page;
  if (active && location.hash !== ownRoute.current) {
    ownRoute.current = location.hash;
    requested.current = nextPage;
  }
  const first = useAsync((signal) => api(`/documents/${encodeURIComponent(filename)}`, { signal }),
    [filename], { enabled: Boolean(filename), keep: false });
  const total = first.data?.page_count;
  if (first.data && seed !== first.data) {
    const currentPage = Math.min(Math.max(1, requested.current), total || 1);
    setSeed(first.data);
    setPage(currentPage);
    setInputPage(String(currentPage));
  }
  const [savePage, saved] = useAction(async () => {
    const result = await api("/labs/pdf", { method: "POST", body: { filename, page: Number(inputPage), parse, save: true } });
    refreshLabVersions("pdf");
    if (parseHash().view === "pdf") openLabVersion("pdf", result.history_id);
  });
  const [saveVersion, version] = useAction(async () => {
    const result = await saveDataVersion("pdf", { filename, parse });
    refreshLabVersions("pdf");
    if (parseHash().view === "pdf") openLabVersion("pdf", result.record_id, result.kind);
  });
  const update = (value, notify = true) => {
    setPage(value);
    setInputPage(String(value));
    if (parseHash().view !== "pdf") return;
    setRouteParams({ doc: filename, page: value }, { notify });
    ownRoute.current = location.hash;
    requested.current = value;
  };
  useEffect(() => { setTocOpen(!compact); }, [compact]);
  useEffect(() => {
    if (!active || !first.data) return;
    setSelection(filename);
    update(page);
  }, [first.data]);
  useEffect(() => {
    if (!active || !total || !targetPage || nextPage === page) return;
    const valid = Math.max(1, Math.min(total, nextPage));
    scroll.current?.(valid);
    update(valid);
  }, [active, nextPage, targetFile]);

  function changeDocument(file) {
    setSelection(file);
    setRouteParams({ doc: file, page: 1 });
    ownRoute.current = location.hash;
    requested.current = 1;
    setPage(1);
    setInputPage("1");
  }

  return <section id="view-pdf" className="view-section">
    <LabHeader title="PDF 분석" />
    <LabVersions stage="pdf" active={active} />
    <section id="lab-pdf" className="lab-pane">
      <form id="pdf-form" className="form-stack toolbar keep" onSubmit={(e) => {
        e.preventDefault();
        scroll.current?.(Number(inputPage));
        update(Number(inputPage));
      }}>
        <div className="inline-form">
          <DocumentSelect id="pdf-doc-select" files={files} value={filename} onChange={changeDocument} />
          <label className="narrow">쪽<input id="pdf-page-num" type="number" min="1" max={total} required value={inputPage}
            onChange={(e) => setInputPage(e.target.value)} /></label>
          <span id="pdf-page-total" className="small faint pdf-total">{total && `/ ${total.toLocaleString("ko")}쪽`}</span>
          <Button type="submit" disabled={!total}>이동</Button><span className="toolbar-gap" aria-hidden="true" />
          <Button id="pdf-run" className="btn btn-primary" busy={saved.busy} disabled={!total || !parse}
            onClick={(e) => { if (e.currentTarget.form.reportValidity()) savePage(); }}>이 쪽 파싱 저장</Button>
          <Button busy={version.busy} disabled={!total || !parse || Boolean(inputError)} onClick={saveVersion}>문서 파싱 버전 저장</Button>
          <SaveSettingButton stage="parse" config={parse} className="btn btn-sm">파싱 설정 저장</SaveSettingButton>
        </div>
        <div className="inline-form">
          <label className="inline-label small">파서<select id="pdf-parser" value={parse?.op || ""} onChange={(e) => {
            const next = newStep(ops, "parse", e.target.value);
            if ("extract_images" in next.params) next.params.extract_images = false;
            setDraft(next);
          }}>{ops.forSlot("parse").map((op) => <option key={op.name} value={op.name}>{op.label}</option>)}</select></label>
          <label className="checkbox-label"><input id="pdf-show-text" type="checkbox" checked={showText} onChange={(e) => setShowText(e.target.checked)} /> 추출 텍스트</label>
        </div>
        {parse && <ParamForm key={parse.op} schema={ops.info("parse", parse.op)?.schema} params={parse.params}
          onError={(message) => setInputError(new Error(message))} onChange={(params) => { setInputError(null); setDraft({ ...parse, params }); }} />}
      </form>
      <Status id="pdf-status" error={inputError || saved.error || version.error || first.error || documentError || catalogError} loading={first.loading}>
        {first.loading ? "문서를 여는 중" : !filename && "등록된 PDF가 없습니다."}
      </Status>
      {version.busy && <p className="small faint" role="status">문서 전체를 파싱하는 중입니다.</p>}
      {total > 0 && <PdfViewer key={filename} document={first.data} filename={filename} parse={parse} targetPage={page} active={active}
        showText={showText} tocOpen={tocOpen} setTocOpen={setTocOpen} onPage={(value, notify) => { if (value !== page) update(value, notify); }} controller={scroll} />}
    </section>
  </section>;
}

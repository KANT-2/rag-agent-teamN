import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ParamForm } from "../components/pipeline/ParamForm.jsx";
import { FigureThumbnails } from "../components/previews.jsx";
import { Button, Empty, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { useAction, useAsync, useCompactLayout, useMediaQuery } from "../lib/hooks.js";
import { newStep, operatorIndex } from "../lib/pipeline.js";
import { documents, operators } from "../lib/resources.js";
import { parseHash, setRouteParams, useRoute } from "../lib/router.js";
import { DocumentSelect, LabHeader, SaveSettingButton } from "./labs/LabControls.jsx";
import { openLabHistory } from "./labs/LabHistory.jsx";

const VIEWPORT_MARGIN = 1200;

function preview(filename, page, parse, signal, save = false) {
  return api("/labs/pdf", { method: "POST", signal, body: { filename, page, parse, save } });
}

function PdfPage({ page, data: seed, filename, parse, visible, showText }) {
  const load = useAsync((signal) => preview(filename, page, parse, signal), [filename, page, parse],
    { enabled: visible && !seed, keep: false });
  const data = visible ? seed || load.data : null;
  const info = data?.page;
  const images = data?.images || [];
  return <section className="pdf-page" data-page={page} aria-label={`${page}쪽`}>
    <div className="pdf-page-head"><span className="pdf-page-no">p.{page}</span>
      <span className="pdf-page-info">{[info?.printed_page && `인쇄 ${info.printed_page}쪽`, info?.section_title].filter(Boolean).join(" · ")}</span></div>
    <div className="pdf-page-body">
      <div className={`pdf-img-wrap${data ? "" : " loading"}`}>
        {data && <img alt={`PDF ${page}쪽`} src={data.image} decoding="async" />}
        {load.error && <Status error={load.error} />}
      </div>
      {showText && <div className="pdf-text"><div className="pdf-text-inner">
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
  </section>;
}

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

function PdfViewer({ filename, parse, seed, targetPage, showText, active, onPage, tocOpen, setTocOpen, controller }) {
  const scroller = useRef(null);
  const [visible, setVisible] = useState(() => new Set([seed.page.pdf_page]));
  const [ratio, setRatio] = useState(0.707);
  const frame = useRef(0);
  const reduceMotion = useMediaQuery("(prefers-reduced-motion: reduce)");
  const total = seed.document?.page_count || 1;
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
  }, [active, total, ratio, reduceMotion]);

  useEffect(() => {
    if (!active) return;
    const root = scroller.current;
    const observer = new IntersectionObserver((entries) => {
      setVisible((prior) => {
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

  useEffect(() => {
    if (!seed.image) return;
    let cancelled = false;
    const image = new Image();
    image.src = seed.image;
    image.decode().then(() => {
      if (!cancelled && image.naturalHeight) setRatio(image.naturalWidth / image.naturalHeight);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [seed.image]);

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
      onPage(lo);
    });
  };
  return <div id="pdf-result" className={showText ? "pdf-viewer" : "pdf-viewer no-text"}>
    <PdfToc raw={seed.toc || []} title={seed.document?.title || filename} open={tocOpen} setOpen={setTocOpen}
      page={current} move={(page, smooth) => { onPage(page); move(page, smooth); }} />
    <div ref={scroller} id="pdf-scroll" className="pdf-scroll" tabIndex={0}
      style={{ "--ratio": ratio }} aria-label="PDF 페이지 (스크롤)" onScroll={updatePage}>
      {pages.map((page) => <PdfPage key={page} page={page} data={page === seed.page.pdf_page ? seed : null}
        filename={filename} parse={parse} visible={active && visible.has(page)} showText={showText} />)}
    </div>
  </div>;
}

export function Pdf({ active }) {
  const { params } = useRoute();
  const { data: files = [], error: documentError } = documents.use();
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
  const filename = active && files.includes(targetFile) ? targetFile : files.includes(selection) ? selection : files[0] || "";
  const requested = useRef(1);
  const nextPage = targetPage ? Number(targetPage) || 1 : page;
  if (active && location.hash !== ownRoute.current) {
    ownRoute.current = location.hash;
    requested.current = nextPage;
  }
  const first = useAsync(async (signal) => {
    const from = requested.current;
    try {
      return await preview(filename, from, parse, signal);
    } catch (error) {
      if (error.status !== 404 || from === 1) throw error;
      return preview(filename, 1, parse, signal);
    }
  }, [filename, parse], { enabled: Boolean(active && filename && parse), keep: false });
  const total = first.data?.document?.page_count;
  if (first.data && seed !== first.data) {
    setSeed(first.data);
    setPage(first.data.page.pdf_page);
    setInputPage(String(first.data.page.pdf_page));
  }
  const [savePage, saved] = useAction(async () => {
    const result = await preview(filename, Number(inputPage), parse, undefined, true);
    if (parseHash().view === "pdf") openLabHistory("pdf", result.history_id);
  });
  const update = (value) => {
    setPage(value);
    setInputPage(String(value));
    if (parseHash().view !== "pdf") return;
    setRouteParams({ doc: filename, page: value });
    ownRoute.current = location.hash;
    requested.current = value;
  };
  useEffect(() => { setTocOpen(!compact); }, [compact]);
  useEffect(() => {
    if (!active || !first.data) return;
    setSelection(filename);
    update(first.data.page.pdf_page);
  }, [active, first.data]);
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
    <LabHeader stage="pdf" title="PDF 분석" />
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
      <Status id="pdf-status" error={inputError || saved.error || first.error || documentError || catalogError} loading={first.loading}>
        {first.loading ? "문서를 여는 중" : !filename && "등록된 PDF가 없습니다."}
      </Status>
      {first.data && <PdfViewer key={filename} seed={first.data} filename={filename} parse={parse} targetPage={page} active={active}
        showText={showText} tocOpen={tocOpen} setTocOpen={setTocOpen} onPage={(value) => { if (value !== page) update(value); }} controller={scroll} />}
    </section>
  </section>;
}

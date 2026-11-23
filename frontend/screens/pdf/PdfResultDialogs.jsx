import { Modal } from "../../components/Modal.jsx";
import { Button, LoadState } from "../../components/ui.jsx";
import { api, documentPagePath, qs } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { useOperatorLabels } from "../../lib/resources.js";
import { navigate } from "../../lib/router.js";
import { ParsedPage, PdfImage } from "../workbench/WorkResults.jsx";
import { workPageImage } from "../workbench/work-api.js";

function positivePage(value) {
  const page = Number(value);
  return Number.isSafeInteger(page) && page > 0 ? page : 1;
}

function PageNavigation({ page, total, goTo }) {
  if (total <= 1) return null;
  return (
    <form className="actions work-pdf-navigation" onSubmit={(event) => {
      event.preventDefault();
      goTo(positivePage(new FormData(event.currentTarget).get("page")));
    }}>
      <Button className="btn btn-sm" disabled={page <= 1} onClick={() => goTo(page - 1)}>이전 쪽</Button>
      <label>쪽 번호 <input key={page} name="page" type="number" min={1} max={total} step={1} defaultValue={page} required /></label>
      <span className="small faint">/ {total}쪽</span>
      <Button className="btn btn-sm" type="submit">이동</Button>
      <Button className="btn btn-sm" disabled={page >= total} onClick={() => goTo(page + 1)}>다음 쪽</Button>
    </form>
  );
}

function VersionPage({ response, selection, goTo }) {
  const { label } = useOperatorLabels();
  const { result, settings, work_id: workId } = response;
  const document = result.document || response.document;
  const row = result.rows?.[0] || result.page;
  const preview = selection.kind === "preview";
  const filename = response.source_file || document?.source_file || row?.source_file || selection.filename;
  const sha256 = /^[0-9a-f]{64}$/.test(document?.sha256 || "") ? document.sha256 : null;
  const parse = settings?.parse || (response.step === "parse" ? settings : null);
  const page = result.pdf?.page || row?.pdf_page || 1;
  const total = preview ? 1 : result.pdf?.page_count || document?.page_count || selection.page_count || response.page_count || page;
  const pdf = result.pdf || { page, text: row?.text, printed_page: row?.printed_page };
  const pageRow = row && { ...row, images: result.images || row.images, links: result.links || row.links };
  const source = {
    filename,
    image: (number) => result.image || (workId ? workPageImage(workId, number, filename)
      : `/api${documentPagePath(filename, number)}/image${qs({ sha256 })}`),
    goTo: preview ? (number) => navigate("pdf", { doc: filename, page: number }) : goTo,
  };

  return (
    <div className="form-stack pdf-version-comparison">
      <div className="actions small version-metadata">
        {filename && <strong>{filename}</strong>}
        <span className="faint">버전 <code>{selection.version || selection.record_id}</code></span>
        {parse?.op && <span>파서 · {label("parse", parse.op)}</span>}
      </div>
      {parse?.op && <details className="details-block">
        <summary>파싱 설정</summary>
        <pre className="code-box">{JSON.stringify(parse, null, 2)}</pre>
      </details>}
      <PageNavigation page={page} total={total} goTo={goTo} />
      <ParsedPage key={`${filename}:${page}`} result={{ pdf, rows: pageRow ? [pageRow] : [] }} source={source} scrollContent />
    </div>
  );
}

export function PdfVersionDialog({ selection, onPage, onClose }) {
  const page = selection.kind === "preview" ? null : Math.min(positivePage(selection.page), selection.page_count || Infinity);
  const filename = selection.kind === "work" ? selection.filename : null;
  const result = useAsync((signal) => api("/labs/history/pdf/result", {
    signal, query: { kind: selection.kind, record_id: selection.record_id, pdf_page: page, filename, limit: 1 },
  }), [selection.kind, selection.record_id, page, filename]);

  return (
    <Modal id="pdf-version-result" open onClose={onClose} title="파싱 결과">
      <div className="pdf-page-feedback">
        <LoadState loading={result.loading} error={result.error} retry={result.reload}>
          {result.data ? `${page}쪽을 불러오는 중입니다.` : "파싱 결과를 불러오는 중입니다."}
        </LoadState>
        {result.error && page > 1 && <Button className="btn btn-sm" onClick={() => onPage(1)}>첫 쪽 보기</Button>}
      </div>
      {result.data && <VersionPage response={result.data} selection={selection} goTo={onPage} />}
    </Modal>
  );
}

export function RawPdfDialog({ filename, position, onPage, onClose }) {
  const document = useAsync((signal) => api(`/documents/${encodeURIComponent(filename)}`, { signal }), [filename], { keep: false });
  const total = document.data?.page_count;
  const page = Math.min(positivePage(position), total || Infinity);
  const error = total === 0 ? "PDF에 표시할 쪽이 없습니다." : document.error;

  return (
    <Modal id="pdf-original-result" open onClose={onClose} title="원본 PDF" subtitle={filename}>
      <LoadState loading={document.loading} error={error} retry={document.reload}>원본 PDF를 불러오는 중입니다.</LoadState>
      {total > 0 && <div className="form-stack">
        <PageNavigation page={page} total={total} goTo={onPage} />
        <figure className="work-pdf-figure">
          <figcaption>원본 PDF {page}쪽</figcaption>
          <PdfImage key={page} page={page} src={`/api${documentPagePath(filename, page)}/image`} />
        </figure>
      </div>}
    </Modal>
  );
}

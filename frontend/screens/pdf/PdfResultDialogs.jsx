import { stageSettingSummary } from "../../lib/stage-settings.js";
import { CopyText } from "../../components/CopyText.jsx";
import { VersionStory } from '../../components/VersionStory.jsx';
import { Field, TextInput } from "../../components/form.jsx";
import { Modal } from "../../components/Modal.jsx";
import { Button, LoadState } from "../../components/ui.jsx";
import { api, apiUrl, documentPagePath } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { useOperatorLabels } from "../../lib/resources.js";
import { ParsedPage, PdfImage } from "../workbench/WorkResults.jsx";
import { workPageImage } from "../workbench/work-api.js";

function positivePage(value) {
  const page = Number(value);
  return Number.isSafeInteger(page) && page > 0 ? page : 1;
}

function PageNavigation({ page, total, goTo }) {
  if (total <= 1) return null;
  return (
    <form className="actions" onSubmit={(event) => {
      event.preventDefault();
      goTo(positivePage(new FormData(event.currentTarget).get("page")));
    }}>
      <Button className="btn btn-sm" disabled={page <= 1} onClick={() => goTo(page - 1)}>이전 쪽</Button>
      <Field label="쪽 번호" inline><TextInput controlWidth="4.5rem" key={page} name="page" type="number" min={1} max={total} step={1} defaultValue={page} required /></Field>
      <span className="small faint">/ {total}쪽</span>
      <Button className="btn btn-sm" type="submit">이동</Button>
      <Button className="btn btn-sm" disabled={page >= total} onClick={() => goTo(page + 1)}>다음 쪽</Button>
    </form>
  );
}

function VersionPage({ response, selection, goTo }) {
  const { label, catalog } = useOperatorLabels();
  const { result, settings, work_id: workId } = response;
  // 저장 버전은 result.document, 보관본은 response.document 에 문서 정보가 있다.
  const doc = result.document || response.document;
  const row = result.rows?.[0] || result.page;
  // 작업 결과·보관본은 response.source_file, 저장 버전은 문서 정보의 source_file 로 원본 이름을 준다.
  const filename = response.source_file ?? doc?.source_file;
  const sha256 = /^[0-9a-f]{64}$/.test(doc?.sha256 || "") ? doc.sha256 : null;
  const parse = settings?.parse || (response.step === "parse" ? settings : null);
  const page = result.pdf?.page || row?.pdf_page || 1;
  const total = result.pdf?.page_count || doc?.page_count || selection.page_count || response.page_count || page;
  const pdf = result.pdf || { page, text: row?.text, printed_page: row?.printed_page };
  const source = {
    filename,
    image: (number) => (workId ? workPageImage(workId, number, filename)
      : apiUrl(`${documentPagePath(filename, number)}/image`, { sha256 })),
    goTo,
  };

  return (
    <div className="form-stack pdf-version-comparison">
      <div className="actions small version-metadata">
        {filename && <strong>{filename}</strong>}
        {parse?.op && <span>파서 · {label("parse", parse.op)}</span>}
      </div>
      {parse?.op && <p className="small faint result-settings">파싱 설정 · {stageSettingSummary("parse", parse, catalog)} <CopyText text={() => ({ version: selection.version || selection.record_id, parse })} label="설정 복사" /></p>}
      <PageNavigation page={page} total={total} goTo={goTo} />
      <ParsedPage key={`${filename}:${page}`} result={{ pdf, rows: row ? [row] : [] }} source={source} scrollContent />
    </div>
  );
}

export function PdfVersionDialog({ selection, onPage, onClose }) {
  const page = Math.min(positivePage(selection.page), selection.page_count || Infinity);
  const filename = selection.kind === "work" ? selection.filename : null;
  const result = useAsync((signal) => api("/labs/history/pdf/result", {
    signal, query: { kind: selection.kind, record_id: selection.record_id, pdf_page: page, filename, limit: 1 },
  }), [selection.kind, selection.record_id, page, filename]);

  return (
    <Modal id="pdf-version-result" open onClose={onClose} title="문서 읽기 결과" subtitle={selection.filename || "문서에서 꺼낸 글과 표를 확인해요"}>
    <VersionStory stage="pdf" record={{...selection,kind:selection.kind,record_id:selection.record_id}}/>
      <div className="pdf-page-feedback">
        <LoadState loading={result.loading} error={result.error} retry={result.reload}>
          {result.data ? `${page}쪽을 불러오는 중이에요.` : "문서 읽기 결과를 불러오는 중이에요."}
        </LoadState>
        {result.error && page > 1 && <Button className="btn btn-sm" onClick={() => onPage(1)}>첫 쪽 보기</Button>}
      </div>
      {result.data && <VersionPage response={result.data} selection={selection} goTo={onPage} />}
    </Modal>
  );
}

export function RawPdfDialog({ filename, position, onPage, onClose }) {
  const original = useAsync((signal) => api(`/documents/${encodeURIComponent(filename)}`, { signal }), [filename], { keep: false });
  const total = original.data?.page_count;
  const page = Math.min(positivePage(position), total || Infinity);
  const error = total === 0 ? "PDF에 표시할 쪽이 없어요." : original.error;

  return (
    <Modal id="pdf-original-result" open onClose={onClose} title="원본 PDF" subtitle={filename}>
      <div className="pdf-original-feedback"><LoadState loading={original.loading} error={error} retry={original.reload}>원본 PDF를 불러오는 중이에요.</LoadState></div>
      {total > 0 && <div className="form-stack">
        <PageNavigation page={page} total={total} goTo={onPage} />
        <figure className="work-pdf-figure">
          <figcaption>원본 PDF {page}쪽</figcaption>
          <PdfImage key={page} page={page} src={apiUrl(`${documentPagePath(filename, page)}/image`)} />
        </figure>
      </div>}
    </Modal>
  );
}

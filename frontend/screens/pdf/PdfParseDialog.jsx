import { useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { ParamForm } from "../../components/pipeline/ParamForm.jsx";
import { Button, LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { newStep, operatorIndex } from "../../lib/pipeline.js";
import { documents, operators } from "../../lib/resources.js";
import { DocumentSelect, SaveSettingButton } from "../labs/LabControls.jsx";

function defaultParse(ops, name) {
  const step = newStep(ops, "parse", name);
  if (step && "extract_images" in step.params) step.params.extract_images = false;
  return step;
}

export function PdfParseDialog({ initial, onClose, onQueued, onOpenVersion }) {
  const { data: files = [], error: filesError, loading: filesLoading } = documents.use();
  const { data: catalog, error: catalogError, loading: catalogLoading } = operators.use();
  const ops = useMemo(() => operatorIndex(catalog), [catalog]);
  const parsers = ops.forSlot("parse");
  const [document, setDocument] = useState(initial.filename || "");
  const [draft, setDraft] = useState(initial.parse || null);
  const [inputError, setInputError] = useState(null);
  const unavailableDocument = Boolean(document && !files.includes(document));
  const filename = document ? (unavailableDocument ? "" : document) : files[0] || "";
  const parse = useMemo(() => {
    const name = ops.info("parse", draft?.op)?.name || ops.info("parse", "pymupdf")?.name || ops.forSlot("parse")[0]?.name;
    return name && (draft?.op === name ? draft : defaultParse(ops, name));
  }, [draft, ops]);
  const matches = useAsync(async (signal) => {
    await new Promise((resolve) => setTimeout(resolve, 180));
    signal.throwIfAborted();
    return api("/data/versions/pdf/matches", { method: "POST", body: { filename, parse }, signal });
  }, [filename, parse], { enabled: Boolean(filename && parse && !inputError), keep: false });
  const [start, job] = useAction(async () => {
    await api("/data/versions/pdf", { method: "POST", body: { filename, parse } });
    onQueued();
  });

  return <Modal open onClose={onClose} title="새 파싱" as="form" id="pdf-new-parse"
    bodyProps={{ id: "pdf-new-parse-form", onSubmit: (event) => {
      event.preventDefault();
      if (matches.data && !inputError) start();
    } }}
    footer={<>
      <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
      <SaveSettingButton stage="parse" config={parse} disabled={Boolean(inputError)}>파싱 설정 저장</SaveSettingButton>
      {matches.data?.selected && <Button onClick={() => onOpenVersion(matches.data.selected)}>기존 버전 열기</Button>}
      <Button type="submit" form="pdf-new-parse-form" className="btn btn-primary" busy={job.busy}
        disabled={!filename || !parse || !matches.data || Boolean(inputError)}>
        {matches.data?.selected ? "다시 파싱" : "파싱 시작"}
      </Button>
    </>}>
    <div className="field-grid">
      <DocumentSelect id="pdf-parse-document" files={files} value={filename} onChange={setDocument}
        placeholder={unavailableDocument && files.length > 0 ? "문서를 선택하세요" : undefined} />
      <label>파서<select id="pdf-parse-parser" value={parse?.op || ""} onChange={(event) => {
        setInputError(null);
        setDraft(defaultParse(ops, event.target.value));
      }}>
        {parsers.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
      </select></label>
    </div>
    {parse && <ParamForm key={parse.op} schema={ops.info("parse", parse.op)?.schema} params={parse.params}
      onError={(message) => setInputError(new Error(message))}
      onChange={(params) => { setInputError(null); setDraft({ ...parse, params }); }} />}
    <LoadState loading={filesLoading} error={filesError} retry={documents.reload}>문서 목록을 불러오는 중입니다.</LoadState>
    <LoadState loading={catalogLoading} error={catalogError} retry={operators.reload}>파서 목록을 불러오는 중입니다.</LoadState>
    {unavailableDocument && !filesLoading && !filesError && <p className="note">원본 PDF를 찾을 수 없습니다. {document}</p>}
    <Status error={inputError || job.error} />
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>
      같은 설정으로 파싱된 문서를 확인하는 중입니다.
    </LoadState>
    {matches.data?.documents.length > 0 && <section className="form-stack" aria-label="같은 설정으로 파싱된 문서">
      <h3>같은 설정으로 파싱된 문서</h3>
      <ul className="rows version-metadata">
        {matches.data.documents.map((record) => <li key={record.record_id}>
          <button type="button" className="link-btn" onClick={() => onOpenVersion(record)}>
            {record.filename} · {record.version}
          </button>
        </li>)}
      </ul>
    </section>}
  </Modal>;
}

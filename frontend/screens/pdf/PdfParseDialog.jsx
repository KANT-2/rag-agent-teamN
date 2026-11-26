import { useSuggestedName, useTakenAliases } from "../../lib/suggest-name.js";
import { OptionExamples } from "../../components/OptionExamples.jsx";
import { StageIntro } from "../../components/Glossary.jsx";
import { Field, FieldGrid, Select, TextInput } from "../../components/form.jsx";
import { useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { ParamForm } from "../../components/pipeline/ParamForm.jsx";
import { LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { newStep, operatorIndex } from "../../lib/pipeline.js";
import { documents, operators } from "../../lib/resources.js";
import { InvalidFieldsContext, useInvalidFields } from "../../lib/validity.js";
import { CreateDialogFooter, useMatches } from "../labs/CreateDialog.jsx";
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
  const [purpose,setPurpose]=useState(initial.purpose || "");
  const [chosenFile, setChosenFile] = useState(initial.filename || "");
  const [draft, setDraft] = useState(initial.parse || null);
  const [inputError, setInputError] = useState(null);
  const [invalidField, reportInvalid] = useInvalidFields();
  const unavailableDocument = Boolean(chosenFile && !files.includes(chosenFile));
  const filename = chosenFile ? (unavailableDocument ? "" : chosenFile) : files[0] || "";
  const parse = useMemo(() => {
    const name = ops.info("parse", draft?.op)?.name || ops.info("parse", "pymupdf")?.name || ops.forSlot("parse")[0]?.name;
    return name && (draft?.op === name ? draft : defaultParse(ops, name));
  }, [draft, ops]);
  const matches = useMatches("/data/versions/pdf", { filename, parse }, filename && parse && !inputError && !invalidField);
  const takenAliases = useTakenAliases("pdf");
  const [alias, setAlias] = useSuggestedName([filename, parse?.op], takenAliases);
  const [start, job] = useAction(async () => {
    await api("/data/versions/pdf", { method: "POST", body: { filename, parse, alias, purpose } });
    onQueued();
  });

  return <Modal open onClose={onClose} title="문서 읽기" as="form" id="pdf-new-parse"
    bodyProps={{ id: "pdf-new-parse-form", onSubmit: (event) => {
      event.preventDefault();
      if (invalidField) invalidField();
      else if (matches.data && !inputError) start();
    } }}
    footer={<CreateDialogFooter formId="pdf-new-parse-form" onClose={onClose} existing={matches.data?.selected}
      onOpen={onOpenVersion} startLabel="문서 읽기 실행" rerunLabel="문서 다시 읽기" busy={job.busy}
      disabled={!filename || !parse || !matches.data || Boolean(inputError || invalidField)}>
      <SaveSettingButton stage="parse" config={parse} disabled={Boolean(inputError || invalidField)}>파싱 설정 저장</SaveSettingButton>
    </CreateDialogFooter>}>
    <div className="settings-example-layout"><div className="settings-controls">
    <StageIntro name="parse" />
    <Field label="이번에 확인하고 싶은 것 (선택)"><TextInput value={purpose} onChange={event=>setPurpose(event.target.value)} maxLength={2000} placeholder="예: 조각을 키우면 앞뒤 설명을 함께 찾을까요?"/></Field>
    <Field label="별칭"><TextInput value={alias} onChange={(event) => setAlias(event.target.value)} maxLength={120} placeholder="겹치지 않는 이름을 미리 채워 뒀어요" /></Field>
    <FieldGrid>
      <DocumentSelect id="pdf-parse-document" files={files} value={filename} onChange={setChosenFile}
        placeholder={unavailableDocument && files.length > 0 ? "문서를 선택하세요" : undefined} />
      <Field label="문서를 읽을 방법"><Select id="pdf-parse-parser" value={parse?.op || ""} onChange={(event) => {
        setInputError(null);
        setDraft(defaultParse(ops, event.target.value));
      }}>
        {parsers.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
      </Select></Field>
    </FieldGrid>
    <InvalidFieldsContext.Provider value={reportInvalid}>
    {parse && <ParamForm key={parse.op} schema={ops.info("parse", parse.op)?.schema} params={parse.params}
      onError={(message) => setInputError(new Error(message))}
      onChange={(params) => { setInputError(null); setDraft({ ...parse, params }); }} />}
    </InvalidFieldsContext.Provider>
    <LoadState loading={filesLoading} error={filesError} retry={documents.reload}>문서 목록을 불러오는 중이에요.</LoadState>
    <LoadState loading={catalogLoading} error={catalogError} retry={operators.reload}>파서 목록을 불러오는 중이에요.</LoadState>
    {unavailableDocument && !filesLoading && !filesError && <p className="note">원본 PDF를 찾을 수 없어요. {chosenFile}</p>}
    <Status error={inputError || job.error} />
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>
      같은 설정으로 파싱된 문서를 확인하는 중이에요.
    </LoadState>
    {matches.data?.documents.length > 0 && <section className="form-stack" aria-label="같은 설정으로 파싱된 문서">
      <h3>같은 설정으로 파싱된 문서</h3>
      <ul className="rows version-metadata">
        {matches.data.documents.map((record) => <li key={record.record_id}>
          <button type="button" className="link-btn" onClick={() => onOpenVersion(record)}>
            {record.filename} · 준비한 결과 보기
          </button>
        </li>)}
      </ul>
    </section>}
    </div>
    <OptionExamples stage="parse" current={initial.parse || {op:"pymupdf",params:{}}} changed={parse} filename={filename} />
    </div>
  </Modal>;
}

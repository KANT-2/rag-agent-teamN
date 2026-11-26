import { helpCopy } from "../../lib/help-copy.js";
import { OPTION_COPY, BASIC_OPTIONS } from "../../lib/option-copy.js";
import { Checkbox, Field, FieldGrid, FieldNote, Select, TextArea, TextInput } from "../form.jsx";
/**
 * 연산자 파라미터 폼. 연산자의 JSON Schema 로 그린다:
 * title → 라벨, description → 도움말, minimum/maximum → 입력 범위, x-ref → 인덱스, 계층 이름 고르기,
 * x-widget=textarea/json → 여러 줄/JSON 입력, x-embedding-dimensions → 모델별 출력 차원 제한,
 * x-hidden → 그리지 않음, x-stored-in → 서버가 저장한 원문의 참조({sha256, chars})가 든 파라미터 이름.
 */
import { createContext, useContext, useId, useRef, useState } from "react";

export const WorkParamLayout = createContext(false);

import { api } from "../../lib/api.js";
import { catalogMessage, useModels } from "../../lib/models.js";
import { paramKind, parseStringLines } from "../../lib/pipeline.js";
import { useReportInvalid } from "../../lib/validity.js";
import { ModelOptions } from "../ui.jsx";

/** 모델에 따라 출력 차원이 고정이거나 범위가 정해진 임베딩 (x-embedding-dimensions) */
function dimensionSpec(schema, model) {
  const limits = schema["x-embedding-dimensions"];
  if (!limits) return null;
  const spec = Object.hasOwn(limits, model) ? limits[model] : {};
  const note = spec.fixed != null ? `출력 ${spec.fixed}차원 고정`
    : spec.max ? `출력 ${spec.min}~${spec.max}차원  기본 ${spec.default}차원` : schema["x-embedding-dimension-note"];
  return { ...spec, note };
}

function ModelNote({ kind, id }) {
  const models = useModels(true);
  const message = catalogMessage(models, kind);
  return (
    <>
      <ModelOptions id={id} data={models} kind={kind} />
      {message && <FieldNote as="span">{message}</FieldNote>}
    </>
  );
}

function ParamField({ name, prop, value, stored, refs, onChange, modelKind, dims, onError, compact }) {
  const id = useId();
  const kind = paramKind(prop);
  const [linesDraft, setLinesDraft] = useState(null);
  const [loading, setLoading] = useState(false);
  const [invalid, setInvalid] = useState(() => kind.kind === "json" && !stored && !String(value ?? prop.default ?? "").trim());
  const inputRef = useRef(null);
  useReportInvalid(invalid, () => {
    for (let node=inputRef.current?.parentElement; node; node=node.parentElement) if (node.tagName === 'DETAILS') node.open=true;
    inputRef.current?.focus();
  });
  const originalLabel = prop.title && prop.title.toLowerCase() !== name.replace(/_/g, " ") ? prop.title : name;
  const label = compact ? originalLabel : OPTION_COPY[name]?.[0] || originalLabel;
  const hintText = compact ? helpCopy(prop.description) : OPTION_COPY[name]?.[1] || helpCopy(prop.description);
  const recommendation = !compact && kind.kind === "number" ? ` 추천값: ${prop.default ?? value ?? '기본값'}${kind.min != null || kind.max != null ? `  범위: ${kind.min ?? '제한 없음'}~${kind.max ?? '제한 없음'}` : ''}.` : '';
  const hint = hintText || recommendation ? <FieldNote id={`${id}-hint`} as="span">{hintText}{recommendation}</FieldNote> : null;
  const describedBy = hint ? `${id}-hint` : undefined;
  const current = value ?? prop.default;

  if (kind.kind === "bool") {
    return (
      <div className="cfg-bool">
        <Checkbox id={id} aria-describedby={describedBy} checked={Boolean(current)} onChange={(e) => onChange(e.target.checked)}>
          {label}
        </Checkbox>
        {hint}
      </div>
    );
  }

  let input;
  let range = "";
  if (kind.kind === "select" || kind.kind === "ref") {
    const options = kind.kind === "ref" ? (refs[kind.ref] || []) : kind.options;
    input = (
      <Select id={id} value={current ?? ""} aria-describedby={describedBy}
              onChange={(e) => onChange(e.target.value === "" ? (kind.nullable ? null : undefined) : e.target.value)}>
        {kind.nullable && <option value="">{kind.ref === "level" ? "바로 위 부모" : "(기본값)"}</option>}
        {options.map((o) => <option key={o} value={o}>{prop["x-option-labels"]?.[o] || o}</option>)}
        {current != null && current !== "" && !options.includes(current) && <option value={current}>{current} (없음)</option>}
      </Select>
    );
  } else if (kind.kind === "number") {
    const isDim = dims && name === "dim";
    if (!isDim) range = kind.max != null ? ` (${kind.min ?? ""}~${kind.max})` : kind.min != null ? ` (${kind.min} 이상)` : "";
    const min = isDim ? (dims.fixed ?? dims.min ?? 1) : kind.min;
    const max = isDim ? (dims.fixed ?? dims.max) : kind.max;
    input = (
      <TextInput id={id} ref={inputRef} type="number" min={min} max={max} step={kind.integer ? 1 : "any"} aria-describedby={describedBy}
             aria-invalid={invalid || undefined}
             disabled={isDim && dims.fixed != null}
             placeholder={isDim ? (dims.fixed != null ? String(dims.fixed) : dims.default ? `기본 ${dims.default}차원` : "비우면 모델 기본값")
               : (kind.nullable ? "비우면 기본" : undefined)}
             value={current ?? ""}
             onChange={(e) => {
               const raw = e.target.value.trim();
               setInvalid(!e.target.validity.valid);
               if (raw === "") onChange(kind.nullable ? null : undefined);
               else onChange(e.target.validity.valid ? Number(raw) : raw);  // 잘못된 값의 이유는 서버가 알려 준다
             }} />
    );
  } else if (kind.kind === "lines") {
    const text = linesDraft ?? (current || []).map((x) => JSON.stringify(x)).join("\n");
    input = (
      <TextArea compact id={id} ref={inputRef} rows={4} className="mono" spellCheck={false} value={text} aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                onChange={(e) => setLinesDraft(e.target.value)}
                onBlur={(e) => {
                  try {
                    onChange(parseStringLines(e.target.value, label));
                    setLinesDraft(null);
                    setInvalid(false);
                  } catch (err) {
                    setInvalid(true);
                    onError(err.message);
                  }
                }} />
    );
  } else if (kind.kind === "json") {
    // 저장된 설정의 원문은 서버에 한 번만 저장되고 설정에는 참조(stored)만 있다. 비워 두면 그 원문을 그대로 쓴다.
    const validateJson = (text) => {
      setLinesDraft(text);
      if (!text.trim() && stored) {
        inputRef.current?.setCustomValidity("");
        setInvalid(false);
        onChange(undefined);
        return;
      }
      try {
        if (!text.trim()) throw new Error("empty");
        JSON.parse(text);
        inputRef.current?.setCustomValidity("");
        setInvalid(false);
      } catch {
        inputRef.current?.setCustomValidity("올바른 JSON을 입력하세요.");
        setInvalid(true);
        return;
      }
      onChange(text);
    };
    input = <div className="form-stack">
      {stored && !(linesDraft ?? current) && <FieldNote>
        저장된 입력 사용 중  {stored.chars.toLocaleString("ko")}자. 바꾸려면 새 JSON을 붙여 넣으세요.</FieldNote>}
      <TextArea compact id={id} ref={inputRef} rows={12} className="mono" spellCheck={false} value={linesDraft ?? current ?? ""}
        required={!stored} aria-describedby={describedBy} aria-invalid={invalid || undefined}
        placeholder={stored ? "비워 두면 저장된 입력을 그대로 써요." : "외부에서 분석한 JSON을 붙여 넣으세요."}
        onChange={(event) => validateJson(event.target.value)}
        onBlur={(event) => { if (!event.target.checkValidity()) onError("올바른 JSON을 입력하세요."); }} />
      <div className="actions">
        {stored && !(linesDraft ?? current) && <button type="button" className="btn btn-quiet btn-sm" disabled={loading}
          onClick={async () => {
            setLoading(true);
            try {
              validateJson((await api(`/inputs/${stored.sha256}`)).text);
            } catch (err) {
              onError(err.message);
            } finally {
              setLoading(false);
            }
          }}>{loading ? "불러오는 중…" : "저장된 입력 불러와 고치기"}</button>}
        {prop["x-example"] && <button type="button" className="btn btn-quiet btn-sm"
          onClick={() => validateJson(prop["x-example"])}>입력 예시 넣기</button>}
      </div>
    </div>;
  } else if (kind.kind === "textarea") {
    input = <TextArea compact id={id} rows={5} spellCheck={false} value={current ?? ""} aria-describedby={describedBy}
                      onChange={(e) => onChange(e.target.value)} />;
  } else {
    const modelList = name === "model" && modelKind;
    input = <TextInput id={id} type="text" autoComplete="off" spellCheck={false} value={current ?? ""} aria-describedby={describedBy}
                   list={modelList ? `${id}-models` : undefined}
                   onChange={(e) => onChange(e.target.value === "" && kind.nullable ? null : e.target.value)} />;
  }
  return (
    <Field htmlFor={id} label={<>{label}{range}</>} className={["lines", "textarea", "json"].includes(kind.kind) ? "cfg-wide" : ""}>
      {input}
      {name === "model" && modelKind && <ModelNote kind={modelKind} id={`${id}-models`} />}
      {hint}
    </Field>
  );
}

/**
 * params 를 고치는 폼. onChange(새 params). refs = {index: [...], level: [...]} (x-ref 고르기 목록).
 * modelKind: OpenAI 모델 후보를 붙일 종류 (generation | embedding)
 */
export function ParamForm({ schema, params, onChange, refs = {}, modelKind = null, onError = () => {} }) {
  const compact = useContext(WorkParamLayout);
  const props = Object.entries(schema?.properties || {}).filter(([, prop]) => !prop["x-hidden"]);
  if (!props.length) return null;
  const model = params.model ?? schema.properties.model?.default;
  const dims = dimensionSpec(schema, model);
  const set = (key, value) => {
    const next = { ...params };
    if (value === undefined) delete next[key];
    else next[key] = value;
    // 출력 차원이 고정인 모델로 바꾸면 적어 둔 차원은 지운다
    if (key === "model" && dims && "dim" in next && dimensionSpec(schema, value)?.fixed != null) next.dim = null;
    onChange(next);
  };
  const fields = (items) => <FieldGrid columns={2} className="pe-params">{items.map(([key, prop]) =>
    <ParamField key={key} name={key} prop={prop} value={params[key]} stored={prop["x-stored-in"] ? params[prop["x-stored-in"]] : null}
      refs={refs} modelKind={modelKind} dims={dims} compact={compact} onChange={(value) => set(key, value)} onError={onError} />
  )}</FieldGrid>;
  const basic = props.filter(([key]) => BASIC_OPTIONS.has(key));
  const advanced = props.filter(([key]) => !BASIC_OPTIONS.has(key));
  if (compact) {
    const priority = ([key, prop]) => prop['x-widget'] === 'json' ? 0 : BASIC_OPTIONS.has(key) ? 1 : 2;
    return <>{fields([...props].sort((a, b) => priority(a) - priority(b)))}{dims?.note && <FieldNote>{dims.note}</FieldNote>}</>;
  }
  return <>{fields(basic)}{advanced.length > 0 && <div className="param-more" role="group" aria-label="세부 설정"><p className="param-more-label">세부 설정</p>{fields(advanced)}
    {dims?.note && <FieldNote>{dims.note}</FieldNote>}</div>}</>;
}

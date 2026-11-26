/** Shared form controls. All primitive appearance lives in the ui-* section of styles.css. */
import { Children, createContext, isValidElement, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

const FieldContext = createContext(null);
const classes = (...values) => values.filter(Boolean).join(" ");
const describedBy = (...values) => [...new Set(values.filter(Boolean).flatMap((value) => value.split(/\s+/)))].join(" ") || undefined;

/** One labelled control, with optional help/error text connected to its accessible description. */
export function Field({ label, note, error, htmlFor, id, inline = false, width, className, children, ...props }) {
  const uid = useId();
  const control = Children.toArray(children).find((child) => isValidElement(child) && [TextInput, Select, TextArea, Combobox].includes(child.type));
  const controlId = htmlFor || (control?.type === Combobox && control.props.id ? `${control.props.id}-search` : control?.props.id) || `${uid}-input`;
  const context = { id: controlId, describedBy: describedBy(note && `${uid}-note`, error && `${uid}-error`), error };
  return <div id={id} className={classes("ui-field", inline && "ui-field-inline", width === "narrow" && "ui-field-narrow", width === "grow" && "ui-field-grow", className)} {...props}>
    {label != null && <label htmlFor={controlId}>{label}</label>}
    <FieldContext.Provider value={context}>{children}</FieldContext.Provider>
    {note && <FieldNote as="span" id={`${uid}-note`}>{note}</FieldNote>}
    {error && <span className="ui-field-error" id={`${uid}-error`}>{error}</span>}
  </div>;
}

function useControl(props) {
  const field = useContext(FieldContext);
  return { ...props, id: props.id ?? field?.id,
    "aria-describedby": describedBy(props["aria-describedby"], field?.describedBy),
    "aria-invalid": props["aria-invalid"] ?? (field?.error ? true : undefined) };
}
export function TextInput({ controlWidth, compact = false, monospace = false, ellipsis = false, className, style, ...props }) {
  return <input className={classes("ui-input", controlWidth && "ui-input-sized", compact && "ui-input-compact", monospace && "ui-input-mono", ellipsis && "ui-input-ellipsis", className)}
    style={controlWidth ? { "--ui-control-width": controlWidth, ...style } : style} {...useControl(props)} />;
}
export function Select({ fit = false, className, ...props }) {
  return <select className={classes("ui-select", fit && "ui-select-fit", className)} {...useControl(props)} />;
}
export function TextArea({ compact = false, prose = false, className, ...props }) {
  return <textarea className={classes("ui-textarea", compact && "ui-textarea-compact", prose && "ui-textarea-prose", className)} {...useControl(props)} />;
}
export function FieldNote({ as: Tag = "p", className, ...props }) {
  return <Tag className={classes("ui-field-note", className)} {...props} />;
}

function Toggle({ type, children, label, note, error, className, ...props }) {
  const uid = useId();
  const inputId = props.id || `${uid}-input`;
  return <div className={classes("ui-toggle-field", className)}>
    <label className="ui-toggle" htmlFor={inputId}>
      <input {...props} id={inputId} type={type} className="ui-control"
        aria-describedby={describedBy(props["aria-describedby"], note && `${uid}-note`, error && `${uid}-error`)}
        aria-invalid={props["aria-invalid"] ?? (error ? true : undefined)} />
      <span>{label ?? children}</span>
    </label>
    {note && <FieldNote as="span" id={`${uid}-note`}>{note}</FieldNote>}
    {error && <span className="ui-field-error" id={`${uid}-error`}>{error}</span>}
  </div>;
}
export function Radio(props) { return <Toggle {...props} type="radio" />; }
export function Checkbox(props) { return <Toggle {...props} type="checkbox" />; }
/** A native checkbox with the compact, switchable filter-chip appearance. */
export function FilterChip({ children, tone, ...props }) {
  const uid = useId();
  const id = props.id || `${uid}-filter`;
  return <label className="filter-chip" data-tone={tone} htmlFor={id}>
    <input {...props} id={id} type="checkbox" /><span>{children}</span>
  </label>;
}
export function RadioGroup({ direction = "horizontal", role = "radiogroup", className, ...props }) {
  return <div className={classes("ui-radio-group", direction === "vertical" && "ui-radio-group-vertical", className)} role={role} {...props} />;
}

/** List semantics are owned here so radio and multi-select cards share identical markup. */
export function OptionList({ className, ...props }) {
  return <ul className={classes("ui-option-list", className)} {...props} />;
}
export function OptionCard({ type = "radio", title, subtitle, code, summary, children, className, ...props }) {
  const uid = useId();
  return <li className="ui-option-item"><label className={classes("ui-option-card", className)} htmlFor={props.id || uid}>
    <input {...props} id={props.id || uid} type={type} className="ui-control" />
    <span className="ui-option-content">
      {title && <strong>{title}</strong>}{subtitle && <span>{subtitle}</span>}{code && <code>{code}</code>}
      {summary && <span className="ui-option-summary">{summary}</span>}{children}
    </span>
  </label></li>;
}
export function FieldSet({ legend, variant = "bordered", className, children, ...props }) {
  return <fieldset className={classes("ui-fieldset", variant === "plain" && "ui-fieldset-plain", className)} {...props}>
    {legend != null && <legend>{legend}</legend>}{children}
  </fieldset>;
}
export function FieldGrid({ columns = 4, className, style, ...props }) {
  return <div className={classes("ui-field-grid", className)} style={{ "--ui-field-columns": columns, "--ui-field-compact-columns": Math.min(columns, 2), ...style }} {...props} />;
}

/** Searchable single selection. The list takes space inside the scrolling body of a modal. */
export function Combobox({ id, label, choices, value, onChange, placeholder, className, ...props }) {
  const uid = useId();
  const listId = `${id || uid}-options`;
  const [query, setQuery] = useState(null);
  const [active, setActive] = useState(-1);
  const list = useRef(null);
  const selected = choices.find((item) => item.value === value) || choices[0];
  const filter = query?.trim().normalize().toLocaleLowerCase("ko");
  const matches = choices.filter((item) => !filter || item.name.normalize().toLocaleLowerCase("ko").includes(filter));
  const open = query !== null;
  const close = () => { setQuery(null); setActive(-1); };
  const start = () => { setQuery(""); setActive(Math.max(0, choices.indexOf(selected))); };
  const choose = (item) => { if (item) onChange(item.value); close(); };
  useLayoutEffect(() => {
    if (open) list.current?.scrollIntoView({ block: "nearest" });
  }, [open]);
  useEffect(() => {
    if (open && active >= 0) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  return <div className={classes("ui-combobox", className)}>
    {id && <input id={id} type="hidden" value={selected?.value ?? ""} />}
    <TextInput {...props} id={id ? `${id}-search` : undefined} type="text" role="combobox" aria-label={label} aria-controls={listId}
      aria-expanded={open} aria-activedescendant={open && matches[active] ? `${listId}-${active}` : undefined}
      aria-autocomplete="list" placeholder={placeholder} autoComplete="off" spellCheck={false}
      value={query ?? selected?.name ?? ""} onFocus={start} onClick={() => { if (!open) start(); }} onBlur={close}
      onChange={(event) => { setQuery(event.target.value); setActive(0); }} onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape" && open) { event.preventDefault(); event.stopPropagation(); close(); }
        if (event.key === "Enter" && open) { event.preventDefault(); choose(matches[active]); }
        if (["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault();
          if (!open) start();
          else setActive(Math.min(matches.length - 1, Math.max(0, active + (event.key === "ArrowDown" ? 1 : -1))));
        }
      }} />
    <ul id={listId} ref={list} className="ui-combobox-list" role="listbox" aria-label={label} hidden={!open}>
      {matches.map((item, index) => <li key={item.value} id={`${listId}-${index}`} role="option"
        aria-selected={item.value === selected?.value} className={classes("ui-combobox-option", index === active && "ui-combobox-active")}
        title={item.summary} onMouseDown={(event) => event.preventDefault()} onClick={() => choose(item)}>{item.name}</li>)}
      {!matches.length && <li className="ui-combobox-empty" role="presentation">검색 결과가 없어요.</li>}
    </ul>
  </div>;
}

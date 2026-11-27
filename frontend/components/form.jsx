/** Shared form controls. All primitive appearance lives in the ui-* section of styles.css. */
import { Children, createContext, isValidElement, useContext, useId } from "react";

const FieldContext = createContext(null);
const classes = (...values) => values.filter(Boolean).join(" ");
const describedBy = (...values) => [...new Set(values.filter(Boolean).flatMap((value) => value.split(/\s+/)))].join(" ") || undefined;

/** One labelled control, with optional help text connected to its accessible description. */
export function Field({ label, note, htmlFor, width, className, children, ...props }) {
  const uid = useId();
  const control = Children.toArray(children).find((child) => isValidElement(child) && [TextInput, Select, TextArea].includes(child.type));
  const controlId = htmlFor || control?.props.id || `${uid}-input`;
  const context = { id: controlId, describedBy: note && `${uid}-note` };
  return <div className={classes("ui-field", width === "grow" && "ui-field-grow", className)} {...props}>
    {label != null && <label htmlFor={controlId}>{label}</label>}
    <FieldContext.Provider value={context}>{children}</FieldContext.Provider>
    {note && <FieldNote as="span" id={`${uid}-note`}>{note}</FieldNote>}
  </div>;
}

function useControl(props) {
  const field = useContext(FieldContext);
  return { ...props, id: props.id ?? field?.id, "aria-describedby": describedBy(props["aria-describedby"], field?.describedBy) };
}
export function TextInput({ monospace = false, className, ...props }) {
  return <input className={classes("ui-input", monospace && "ui-input-mono", className)} {...useControl(props)} />;
}
export function Select({ fit = false, className, ...props }) {
  return <select className={classes("ui-select", fit && "ui-select-fit", className)} {...useControl(props)} />;
}
export function TextArea({ compact = false, className, ...props }) {
  return <textarea className={classes("ui-textarea", compact && "ui-textarea-compact", className)} {...useControl(props)} />;
}
export function FieldNote({ as: Tag = "p", className, ...props }) {
  return <Tag className={classes("ui-field-note", className)} {...props} />;
}

/** List semantics are owned here so every option card shares identical markup. */
export function OptionList({ className, ...props }) {
  return <ul className={classes("ui-option-list", className)} {...props} />;
}
export function OptionCard({ code, summary, className, ...props }) {
  const uid = useId();
  return <li className="ui-option-item"><label className={classes("ui-option-card", className)} htmlFor={props.id || uid}>
    <input {...props} id={props.id || uid} type="radio" className="ui-control" />
    <span className="ui-option-content">
      {code && <code>{code}</code>}
      {summary && <span className="ui-option-summary">{summary}</span>}
    </span>
  </label></li>;
}
export function FieldSet({ legend, className, children, ...props }) {
  return <fieldset className={classes("ui-fieldset", className)} {...props}>
    {legend != null && <legend>{legend}</legend>}{children}
  </fieldset>;
}

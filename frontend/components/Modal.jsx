/** 대화상자: <dialog> 를 showModal() 로 연다. 바깥(배경)을 누르거나 Esc 를 누르면 onClose. */
import { useEffect, useId, useRef } from "react";

export function Modal({ open, onClose, title, subtitle = null, size = "lg", actions = null, footer = null,
  id, labelledBy = null, initialFocus = null, as: Body = "div", bodyProps = {}, children }) {
  const ref = useRef(null);
  const backdropPress = useRef(false);
  const headingId = useId();
  const titleId = labelledBy || headingId;

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      if (initialFocus) dialog.querySelector(initialFocus)?.focus();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, initialFocus]);

  return (
    <dialog id={id} ref={ref} className={`modal modal-${size}`} aria-labelledby={titleId}
            onClose={() => { if (open) onClose(); }}
            onCancel={(event) => { event.preventDefault(); onClose(); }}
            onPointerDown={(event) => {
              const box=event.currentTarget.getBoundingClientRect();
              backdropPress.current = event.target===event.currentTarget &&
                (event.clientX<box.left || event.clientX>box.right || event.clientY<box.top || event.clientY>box.bottom);
            }}
            onClick={(event) => {
              if (backdropPress.current && event.target === event.currentTarget) onClose();
              backdropPress.current = false;
            }}>
      {open && (
        <>
          <header className="modal-head">
            <div>
              <h2 id={titleId}>{title}</h2>
              {subtitle && <p className="small faint">{subtitle}</p>}
            </div>
            <div className="actions">
              {actions}
              <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" onClick={onClose}>×</button>
            </div>
          </header>
          <Body className="modal-body" {...bodyProps}>{children}</Body>
          {footer && <footer className="modal-foot">{footer}</footer>}
        </>
      )}
    </dialog>
  );
}

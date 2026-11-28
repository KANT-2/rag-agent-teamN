import { Button } from "./ui.jsx";
/** 대화상자: <dialog> 를 showModal() 로 연다. 바깥(배경)을 누르거나 Esc 를 누르면 onClose. */
import { useEffect, useId, useRef } from "react";

export function Modal({ open, onClose, title, footer = null, id, size, initialFocus = null, children }) {
  const ref = useRef(null);
  const backdropPress = useRef(false);
  const titleId = useId();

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
    <dialog id={id} ref={ref} className={size ? `modal modal-${size}` : "modal"} aria-labelledby={titleId}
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
            </div>
            <div className="actions">
              <Button type="button" variant="ghost" size="small" aria-label="닫기" onClick={onClose}>×</Button>
            </div>
          </header>
          <div className="modal-body">{children}</div>
          {footer && <footer className="modal-foot">{footer}</footer>}
        </>
      )}
    </dialog>
  );
}

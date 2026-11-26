/** 화면 아래 알림(toast)과 확인 대화상자. 어디서든 useToast(), useConfirm() 으로 부른다. */
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

import { Modal } from "./Modal.jsx";

const ToastContext = createContext(() => {});
const ConfirmContext = createContext(async () => false);

export const useToast = () => useContext(ToastContext);
export const useConfirm = () => useContext(ConfirmContext);

export function FeedbackProvider({ children }) {
  const [toast, setToast] = useState(null);
  const [question, setQuestion] = useState(null);
  const timer = useRef(0);

  const show = useCallback((text, isError = false) => {
    setToast({ text, isError });
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(null), 8000);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);

  /** await confirm({ title, message, ok }) → 확인을 누르면 true */
  const confirm = useCallback((options) => new Promise((resolve) => setQuestion({ ...options, resolve })), []);
  const answer = (accepted) => {
    question?.resolve(accepted);
    setQuestion(null);
  };

  return (
    <ToastContext.Provider value={show}>
      <ConfirmContext.Provider value={confirm}>
        {children}
        <div className={`toast ${toast?.isError ? "error" : ""}`.trim()} role="status" aria-live="polite" hidden={!toast}>
          <span>{toast?.text}</span>
          <button type="button" className="btn btn-quiet btn-sm" aria-label="알림 닫기" onClick={() => setToast(null)}>×</button>
        </div>
        <Modal open={Boolean(question)} onClose={() => answer(false)} title={question?.title || "확인"} size="sm"
               initialFocus=".modal-foot .btn-quiet"
               footer={(
                 <>
                   <button type="button" className="btn btn-quiet" onClick={() => answer(false)}>취소</button>
                   <button type="button" className="btn btn-primary" onClick={() => answer(true)}>{question?.ok || "확인"}</button>
                 </>
               )}>
          <p>{question?.message}</p>
        </Modal>
      </ConfirmContext.Provider>
    </ToastContext.Provider>
  );
}

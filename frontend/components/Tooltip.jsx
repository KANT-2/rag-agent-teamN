import { createPortal } from "react-dom";
/** data-tip 속성이 있는 요소에 마우스를 올리거나 초점을 주면 그 내용을 띄운다 (화면 전체에 하나). */
import { useEffect, useRef, useState } from "react";

export function Tooltip() {
  const ref = useRef(null);
  const [tip, setTip] = useState(null);

  useEffect(() => {
    const target = (event) => event.target.closest?.("[data-tip]");
    const onOver = (event) => {
      const t = target(event);
      setTip(t ? { text: t.getAttribute("data-tip"), x: event.clientX, y: event.clientY, host: t.closest("dialog[open]") } : null);
    };
    const onMove = (event) => setTip((current) => (current ? { ...current, x: event.clientX, y: event.clientY } : current));
    const onFocus = (event) => {
      const t = target(event);
      if (!t) return setTip(null);
      const r = t.getBoundingClientRect();
      return setTip({ text: t.getAttribute("data-tip"), x: r.left, y: r.bottom - 8, host: t.closest("dialog[open]") });
    };
    const hide = () => setTip(null);
    const onKey = event => { if (event.key === "Escape") hide(); };
    document.addEventListener("keydown",onKey);
    document.addEventListener("pointerover", onOver);
    document.addEventListener("pointermove", onMove);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("focusout", hide);
    window.addEventListener("scroll", hide, { passive: true });
    return () => {
      document.removeEventListener("keydown",onKey);
      document.removeEventListener("pointerover", onOver);
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("focusout", hide);
      window.removeEventListener("scroll", hide);
    };
  }, []);

  useEffect(() => {
    const node = ref.current;
    if (!node || !tip) return;
    const w = node.offsetWidth, h = node.offsetHeight;
    node.style.left = `${Math.max(8, Math.min(tip.x + 12, innerWidth - w - 8))}px`;
    node.style.top = `${tip.y + h + 24 > innerHeight ? tip.y - h - 10 : tip.y + 16}px`;
  }, [tip]);

  return createPortal(<div id="shared-tooltip" ref={ref} className="tooltip" role="tooltip" hidden={!tip?.text}>{tip?.text}</div>, tip?.host || document.body);
}

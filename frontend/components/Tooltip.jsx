import { createPortal } from "react-dom";
/** data-tip 속성이 있는 요소에 마우스를 올리거나 초점을 주면 그 내용을 띄운다 (화면 전체에 하나). */
import { useEffect, useRef, useState } from "react";

export function Tooltip() {
  const ref = useRef(null);
  const [tip, setTip] = useState(null);

  useEffect(() => {
    let focused=null, hovered=null, pinned=null, pointer={x:0,y:0};
    const target = (event) => event.target.closest?.("[data-tip]");
    const show = () => {
      const t=focused || hovered;
      if(!t) { setTip(null); return; }
      const box=focused ? t.getBoundingClientRect() : null;
      setTip({text:t.getAttribute('data-tip'),x:box ? box.left : pointer.x,
        y:box ? box.bottom-8 : pointer.y,host:t.closest('dialog[open]')});
    };
    const onOver = (event) => {
      hovered=target(event);pointer={x:event.clientX,y:event.clientY};
      if(!focused)show();
    };
    const onMove = (event) => { pointer={x:event.clientX,y:event.clientY}; if(!focused && hovered)show(); };
    const onFocus = (event) => {
      focused=target(event);hovered=null;show();
    };
    const hide = () => { focused=null;hovered=null;pinned=null;setTip(null); };
    const onClick = event => {
      const t=target(event);
      if(!t){hide();return;}
      if(pinned===t){hide();return;}
      pinned=t;focused=t;hovered=null;show();
    };
    const onScroll = () => { if(focused)show();else hide(); };
    const onKey = event => { if (event.key === "Escape") hide(); };
    document.addEventListener("keydown",onKey);
    document.addEventListener("click",onClick);
    document.addEventListener("pointerover", onOver);
    document.addEventListener("pointermove", onMove);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("focusout", hide);
    document.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      document.removeEventListener("keydown",onKey);
      document.removeEventListener("click",onClick);
      document.removeEventListener("pointerover", onOver);
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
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

import { Field, TextInput } from "./form.jsx";
import { href, navigate } from "../lib/router.js";
import { useEffect, useRef, useState } from 'react';
import { GLOSSARY, explanation, glossary } from '../lib/glossary.js';
export function Term({ name, children }) {
  const item = glossary(name);
  return <span className="glossary-term" tabIndex={0} aria-describedby="shared-tooltip" data-tip={explanation(name)}>{children || item?.plain || name}{!children && item?.term !== item?.plain && <small> {item?.term}</small>}</span>;
}
export function StageIntro({ name }) {
  const item = glossary(name);
  if (!item) return null;
  return <div className="stage-intro" style={{"--journey-line":["parse","chunking","embed"].includes(item.key)?"var(--line-prep)":"var(--line-question)"}}><span className="station-symbol" aria-hidden="true"/><div><p><Term name={name} /></p><p>{item.what} {item.analogy}</p><p><strong>이 단계에서 바꾸면 생기는 일</strong> · {item.effect}</p><p className="note">처음이면 기본값 그대로 두고 다음으로 가세요.</p></div></div>;
}
export function GlossaryPanel() {
  const [open, setOpen] = useState(false), [search, setSearch] = useState('');
  const dialog = useRef(null), trigger = useRef(null);
  useEffect(() => { if (open) dialog.current?.showModal(); else dialog.current?.close(); }, [open]);
  return <><button ref={trigger} className="btn btn-sm" type="button" onClick={() => setOpen(true)}>용어</button>
    <dialog ref={dialog} className="glossary-panel" aria-labelledby="glossary-title" onCancel={event => { event.preventDefault(); setOpen(false); }}
      onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setOpen(false); } }}
      onClose={() => { setOpen(false); trigger.current?.focus(); }}>
      <div className="block-head"><h2 id="glossary-title">용어 사전</h2><button className="btn" onClick={() => setOpen(false)}>닫기</button></div>
      <Field label="용어 찾기"><TextInput autoFocus type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="쉬운 이름이나 기술 용어로 찾아요" /></Field>
      <button className="btn" onClick={() => { try { localStorage.removeItem('rag-tour-done'); } catch {} window.dispatchEvent(new Event('rag-tour')); setOpen(false); navigate(href('home')); }}>처음 둘러보기 다시 보기</button>
      <dl>{GLOSSARY.filter(item => [item.plain,item.term,item.what].join(' ').toLowerCase().includes(search.toLowerCase())).map(item => <div key={item.key}><dt><strong>{item.plain}</strong> <small>{item.term}</small></dt><dd>{item.what}<p>{item.analogy}</p><p>{item.effect}</p></dd></div>)}</dl>
      {!GLOSSARY.some(item => [item.plain,item.term,item.what].join(' ').toLowerCase().includes(search.toLowerCase())) && <p>찾는 용어가 없어요. 다른 말로 찾아보세요.</p>}
    </dialog></>;
}

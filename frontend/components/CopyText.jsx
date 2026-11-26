import { useState } from 'react';
/** 화면에 늘어놓지 않아도 되는 기술 값(ID, 원본 JSON, 오류 원문)은 복사 버튼 하나로만 남긴다. */
export function CopyText({ text, label = '기술 정보 복사', className = '' }) {
  const [done, setDone] = useState(false);
  return <span className={`copy-text ${className}`.trim()}>
    <button type="button" className="link-btn" onClick={async () => { const raw = typeof text === 'function' ? text() : text; await navigator.clipboard.writeText(typeof raw === 'string' ? raw : JSON.stringify(raw, null, 2)); setDone(true); setTimeout(() => setDone(false), 1600); }}>{label}</button>
    <span role="status" className="small faint">{done ? '복사했어요.' : ''}</span>
  </span>;
}

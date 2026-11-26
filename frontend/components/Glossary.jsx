import { glossary } from '../lib/glossary.js';

/** 화면의 이름만 표시한다. 용어 설명이나 별도 포커스는 붙이지 않는다. */
export function Term({ name, children }) {
  return children || glossary(name)?.plain || name;
}

export function StageIntro({ name }) {
  const item = glossary(name);
  return item ? <p className="note">{item.what}</p> : null;
}

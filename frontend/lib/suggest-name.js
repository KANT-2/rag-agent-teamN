/** 겹치지 않는 기본 이름(별칭, 작업 이름)을 미리 채워 준다. 사용자가 고치면 그 값을 그대로 둔다. */
import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { useAsync } from "./hooks.js";

export const today = () => new Date().toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric" }).replace(/\.\s?/g, "/").replace(/\/$/, "");
const short = (text, n = 24) => {
  const value = String(text || "");
  const files = value.split(",").map(item => item.trim()).filter(Boolean);
  return files.length > 1 ? `문서 ${files.length}개` : value.replace(/\.pdf$/i, "").slice(0, n);
};

/** base가 taken에 있으면 " 2", " 3"…을 붙인다 (대소문자, 앞뒤 공백 무시) */
export function uniqueName(base, taken) {
  const used = new Set([...taken].map(name => String(name || "").trim().toLocaleLowerCase()));
  if (!used.has(base.trim().toLocaleLowerCase())) return base;
  for (let i = 2; i < 1000; i++) { const name = `${base} ${i}`; if (!used.has(name.toLocaleLowerCase())) return name; }
  return `${base} ${Date.now() % 10000}`;
}

/** parts를 '  '로 이어 기본 이름을 만들고, taken(이미 있는 이름들)과 겹치지 않게 한다. */
export function useSuggestedName(parts, taken) {
  const base = [...parts.map(part => short(part)), today()].filter(Boolean).join("  ");
  const suggestion = uniqueName(base, taken || []);
  const [value, setValue] = useState(suggestion);
  const edited = useRef(false);
  useEffect(() => { if (!edited.current) setValue(suggestion); }, [suggestion]);
  return [value, next => { edited.current = true; setValue(next); }];
}

/** 데이터 준비 단계의 이미 있는 별칭 목록 (최근 100개) */
export function useTakenAliases(stage) {
  const list = useAsync(signal => api(`/data/versions/${stage}`, { signal, query: { limit: 100 } }), [stage]);
  return (list.data?.records || []).flatMap(record => [record.alias, ...(record.members || []).map(member => member.alias)]).filter(Boolean);
}

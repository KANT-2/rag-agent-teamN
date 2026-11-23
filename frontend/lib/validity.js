/**
 * 폼 입력이 올바른지 상태로 모은다. 입력 칸은 useReportInvalid(잘못됨, 보여 주기) 로 알리고,
 * 폼은 useInvalidFields() 로 받은 report 를 InvalidFieldsContext 로 내려 준 뒤 첫 잘못된 칸을 받는다.
 */
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";

export const InvalidFieldsContext = createContext(null);

/** [첫 잘못된 칸의 reveal 함수 또는 null, report]. reveal() 은 그 칸으로 초점을 옮긴다. */
export function useInvalidFields() {
  const [fields, setFields] = useState(() => new Map());
  const report = useCallback((id, reveal) => setFields((prior) => {
    if ((prior.get(id) ?? null) === reveal) return prior;
    const next = new Map(prior);
    if (reveal) next.set(id, reveal);
    else next.delete(id);
    return next;
  }), []);
  return [fields.values().next().value ?? null, report];
}

/** 입력 칸 하나의 상태를 가까운 폼에 알린다. reveal 은 잘못된 칸을 보여 줄 때 부른다. */
export function useReportInvalid(invalid, reveal) {
  const report = useContext(InvalidFieldsContext);
  const id = useId();
  const revealRef = useRef(reveal);
  revealRef.current = reveal;
  const [stable] = useState(() => () => revealRef.current?.());
  useEffect(() => {
    report?.(id, invalid ? stable : null);
  }, [report, id, invalid, stable]);
  useEffect(() => () => report?.(id, null), [report, id]);
}

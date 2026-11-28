/** 데이터 불러오기 훅. 화면이 바뀌거나 다시 요청하면 이전 요청을 취소해, 늦게 온 응답이 화면을 덮지 않는다. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, isAbort } from "./api.js";
import { invalidateSignalRequests } from "./request-cache.js";

/** Read a replay view when its query or the caller's refresh dependencies change. */
export function useReplayContent(id, view, query = {}, { extraDeps = [], ...options } = {}) {
  return useAsync(
    signal => api(`/replays/${id}/content`, { signal, query: { view, ...query } }),
    [id, view, JSON.stringify(query), ...extraDeps],
    { keep: false, ...options },
  );
}

/**
 * const { data, error, loading, reload } = useAsync((signal) => api("/records", { signal }), [deps…])
 * enabled=false 면 부르지 않는다. keep=true 면 다시 부르는 동안 이전 데이터를 그대로 보여 준다.
 */
export function useAsync(load, deps, { enabled = true, keep = true } = {}) {
  const [state, setState] = useState({ request: null, data: undefined, error: null, loading: enabled });
  const [nonce, setNonce] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  const controllerRef = useRef(null);
  const request = useMemo(() => ({}), [enabled, keep, nonce, ...deps]);

  useEffect(() => {
    if (!enabled) {
      setState((s) => ({ request, data: keep ? s.data : undefined, error: null, loading: false }));
      return undefined;
    }
    const controller = new AbortController();
    controllerRef.current = controller;
    const loadNow = loadRef.current;
    setState((s) => ({ request, data: keep ? s.data : undefined, error: null, loading: true }));
    Promise.resolve().then(() => loadNow(controller.signal)).then(
      (data) => { if (!controller.signal.aborted) setState({ request, data, error: null, loading: false }); },
      (error) => {
        if (!controller.signal.aborted && !isAbort(error)) {
          setState((s) => ({ ...s, request, error, loading: false }));
        }
      },
    );
    return () => controller.abort();
  }, [request, enabled, keep]);

  const reload = useCallback(() => {invalidateSignalRequests(controllerRef.current?.signal);setNonce((n) => n + 1);}, []);
  /**
   * 받아 둔 데이터를 직접 고친다 (서버가 돌려준 최신 값으로 바꿀 때).
   * 진행 중인 불러오기는 취소한다: 그보다 먼저 읽기 시작한 응답이 늦게 와서 이 값을 덮으면 안 된다.
   */
  const set = useCallback((next) => {
    controllerRef.current?.abort();
    setState((s) => ({ ...s, data: typeof next === "function" ? next(s.data) : next, error: null, loading: false }));
  }, []);
  if (state.request !== request) return { data: keep ? state.data : undefined, error: null, loading: enabled, reload, set };
  return { data: state.data, error: state.error, loading: state.loading, reload, set };
}

/**
 * useAsync 결과를 when 이 참인 동안 interval 마다 다시 부른다 (진행 중인 작업 지켜보기).
 * 한 번 받은 뒤부터 센다. retryOnError 면 오류가 나도 계속 부른다.
 */
export function usePoll({ data, error, loading, reload }, when, interval, { retryOnError = false } = {}) {
  const due = Boolean(when) && data !== undefined && !loading && (retryOnError || !error);
  useEffect(() => {
    if (!due) return undefined;
    const timer = setTimeout(reload, interval);
    return () => clearTimeout(timer);
  }, [due, data, error, reload, interval]);
}

/**
 * 버튼 하나의 작업 (저장, 실행 등): 실행 중 표시, 오류 문장, 마지막 결과.
 * const [run, { busy, error, reset }] = useAction(async (args) => …)  — reset() 은 오류 문장을 지운다.
 */
export function useAction(action) {
  const [state, setState] = useState({ busy: false, error: null, result: undefined });
  const running = useRef(false);
  const actionRef = useRef(action);
  actionRef.current = action;
  const run = useCallback(async (...args) => {
    if (running.current) return undefined;
    running.current = true;
    setState((s) => ({ ...s, busy: true, error: null }));
    try {
      const result = await actionRef.current(...args);
      setState({ busy: false, error: null, result });
      return result;
    } catch (error) {
      setState((s) => ({ ...s, busy: false, error }));
      return undefined;
    } finally {
      running.current = false;
    }
  }, []);
  const reset = useCallback(() => setState((s) => (s.error ? { ...s, error: null } : s)), []);
  return [run, { ...state, reset }];
}

/** A new filter starts on page one in the same render, before any request can use the old offset. */
export function useQueryPage(key){
 const [page,setPage]=useState(()=>({key,offset:0}));
 const offset=page.key===key?page.offset:0;
 useEffect(()=>{if(page.key!==key)setPage({key,offset:0});},[key,page.key]);
 const setOffset=useCallback(next=>setPage(current=>({key,offset:typeof next==='function'?next(current.key===key?current.offset:0):next})),[key]);
 return [offset,setOffset];
}

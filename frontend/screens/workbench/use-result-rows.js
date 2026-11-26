import { useCallback, useEffect, useRef, useState } from 'react';

/** Immutable saved result rows, loaded in order without replaying the stage. */
export function useResultRows(result, loadRows) {
  const [state, setState] = useState(() => ({source:result, rows:result?.rows || [], busy:false, error:null}));
  const pending = useRef(null);
  useEffect(() => {
    pending.current?.controller.abort();
    pending.current = null;
    setState({source:result, rows:result?.rows || [], busy:false, error:null});
    return () => { pending.current?.controller.abort(); pending.current = null; };
  }, [result]);
  const current = state.source === result ? state : {rows:result?.rows || [], busy:false, error:null};
  const more = Boolean(loadRows && result && current.rows.length < result.total);
  const load = useCallback(async () => {
    if (!more || pending.current) return;
    const request = {controller:new AbortController(), source:result};
    pending.current = request;
    setState(previous => ({...previous, busy:true, error:null}));
    try {
      const next = await loadRows(result, current.rows.length, request.controller.signal);
      if (request.controller.signal.aborted) return;
      if (!next?.rows?.length || next.attempt_id !== result.attempt_id) throw new Error('실행 결과가 변경되었거나 나머지 항목을 불러오지 못했습니다. 화면을 새로고침하세요.');
      setState(previous => previous.source === result ? {...previous, rows:[...previous.rows,...next.rows], busy:false} : previous);
    } catch (error) {
      if (!request.controller.signal.aborted) setState(previous => previous.source === result ? {...previous, busy:false, error} : previous);
    } finally {
      if (pending.current === request) pending.current = null;
    }
  }, [result, loadRows, current.rows.length, more]);
  return {data:result ? {...result, rows:current.rows} : result, more, load, busy:current.busy, error:current.error};
}

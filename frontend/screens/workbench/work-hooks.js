/** 단계별로 만들기 데이터 훅: 작업 목록, 작업 하나, 단계 결과. 진행 중인 실행이 있으면 화면이 열려 있는 동안 다시 받는다. */
import { api } from "../../lib/api.js";
import { useAsync, usePoll } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { fetchWorkResult, workPath } from "./work-api.js";

const POLL_INTERVAL = 1200;

/** 팀 작업 목록 (GET /rag-work) */
export function useWorkList(active, search = "") {
  const list = useAsync((signal) => api("/rag-work", { signal, query: { search } }), [search], { enabled: active });
  usePoll(list, active && list.data?.some(({ job }) => isJobActive(job)), POLL_INTERVAL);
  return list;
}

/** 작업 하나. 실행 중이면 끝날 때까지 다시 받고, 다시 받기가 실패해도 계속 시도한다. */
export function useWork(workId, active) {
  const work = useAsync((signal) => api(workPath(workId), { signal }), [workId]);
  usePoll(work, active && isJobActive(work.data?.job), POLL_INTERVAL, { retryOnError: true });
  return work;
}

/**
 * 고른 단계의 결과(실행 단계) 또는 설정(그 밖의 단계). 같은 작업, 단계 안에서 쪽을 옮기는 동안은 이전 결과를 그대로 보여 준다.
 * offset 은 서버가 맞춘 실제 시작 위치다 (주소의 값이 마지막 쪽을 넘으면 마지막 쪽).
 */
export function useWorkResult(work, stage, { page, offset, filename, showResults }) {
  const identity = work && stage ? `${work.work_id}:${stage.key}` : null;
  const result = useAsync(async (signal) => {
    const data = showResults ? await fetchWorkResult(work.work_id, stage.key, offset, page, filename, signal)
      : { detail: await api(`${workPath(work.work_id, stage.key)}/config`, { signal }) };
    return { ...data, identity };
  }, [identity, work?.revision, page, offset, filename, showResults], { enabled: Boolean(identity) });
  const current = result.data?.identity === identity ? result.data : null;
  return { detail: current?.detail, offset: current?.offset ?? 0, error: result.error, loading: result.loading, retry: result.reload };
}

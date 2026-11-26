/** 여러 화면이 함께 쓰는 서버 목록 (인덱스, 문서, 연산자, 기본 설정 등). 한 번 받아 두고, 작업이 끝나면 다시 받는다. */
import { useEffect } from "react";

import { api, session, useSession } from "./api.js";
import { createStore, useStore } from "./store.js";

function sharedResource(load) {
  const store = createStore({ data: undefined, error: null, loading: false, version: 0 });
  let pending = null;

  function fetchNow() {
    if (pending) return pending;
    store.set((s) => ({ ...s, loading: true }));
    pending = load().then(
      (data) => store.set((s) => ({ data, error: null, loading: false, version: s.version + 1 })),
      (error) => store.set((s) => ({ ...s, error, loading: false })),
    ).finally(() => { pending = null; });
    return pending;
  }

  function use() {
    const state = useStore(store);
    useEffect(() => {
      if (state.data === undefined && !state.loading && !state.error) fetchNow();
    }, [state.data, state.loading, state.error]);
    return state;
  }

  /** 받아 둔 값을 돌려주고, 아직 없으면 받아 온다 (실패하면 그 오류를 던진다). */
  async function ensure() {
    if (store.get().data === undefined) await fetchNow();
    const { data, error } = store.get();
    if (data === undefined) throw error;
    return data;
  }

  return { use, reload: fetchNow, ensure };
}

/** 팀 인덱스 목록 (GET /indexes) */
export const indexes = sharedResource(() => api("/indexes"));
/** 원본 PDF 이름 */
export const documents = sharedResource(() => api("/documents"));
/** 등록된 연산자와 칸 설명 */
export const operators = sharedResource(() => api("/operators"));
/** 팀 기본 설정 (configs/baseline.yaml) */
export const defaultConfig = sharedResource(() => api("/config/default"));
/** 팀 기본 설정에 맞춘 구조 프리셋 (청킹 계층, 인덱스) */
export const presets = sharedResource(async () =>
  api("/config/presets", { method: "POST", body: { config: await defaultConfig.ensure() } }));
/** 저장한 단계 설정 (파싱, 청킹, 임베딩, 답변 등). 새로 저장하면 다시 받는다. */
export const stageSettings = sharedResource(async () => (await api("/stage-settings")).settings);
export const datasetCatalog = sharedResource(() => api("/datasets/catalog"));
export const datasets = sharedResource(() => api("/datasets"));
/** 팀 실험 목록 (설정 본문 제외) */
export const experiments = sharedResource(() => api("/experiments", { query: { compact: true } }));
/** 실험별 사람 기록 요약 (판단, 결정, 수정 시각) */
export const experimentNotes = sharedResource(() => api("/experiment-notes"));

/** 작업(인덱스 빌드, 실험)이 끝나면 결과가 바뀌었을 수 있는 목록을 다시 받는다. */
export function refreshAfterJob() {
  indexes.reload();
  experiments.reload();
}

/** 연산자 칸, 이름 → 화면 라벨. 목록을 아직 못 받았으면 이름 그대로. */
export function useOperatorLabels() {
  const { data } = operators.use();
  const byKey = new Map((data?.operators || []).map((op) => [`${op.slot}.${op.name}`, op]));
  const label = (slot, name) => byKey.get(`${slot}.${name}`)?.label || name;
  const anySlot = (name) => (data?.operators || []).find((op) => op.name === name)?.label || null;
  return { label, anySlot, catalog: data };
}

/** 현재 사용자만 볼 수 있는 원격 연결 상태. 키 원문은 받지 않아요. */
const remoteConnections=new Map();
function connectionFor(state){
  const account=state.google_user?.email || state.profile?.account || 'local';
  if(!remoteConnections.has(account))remoteConnections.set(account,sharedResource(()=>api('/remote-sync/settings')));
  return remoteConnections.get(account);
}
export const remoteConnection={prepare(state){return connectionFor(state).ensure();},use(){return connectionFor(useSession()).use();},reload(){return connectionFor(session.get()).reload();}};

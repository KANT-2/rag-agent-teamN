/** OpenAI 모델 목록 (답변 생성·임베딩 모델 고르기). 실행 키가 바뀌면 다시 받는다. */
import { useEffect } from "react";

import { api, openaiKey, session } from "./api.js";
import { fmtTime } from "./format.js";
import { createStore, useStore } from "./store.js";

const catalog = createStore({ data: null, until: 0, loading: false });
let controller = null;

export function loadModels({ refresh = false } = {}) {
  const info = session.get();
  if (!info.loaded || (info.google_enabled && !info.google_user)) return;
  const current = catalog.get();
  if (!refresh && (current.loading || (current.data && Date.now() < current.until))) return;
  controller?.abort();
  const mine = new AbortController();
  controller = mine;
  catalog.set((s) => ({ ...s, loading: true }));
  api(refresh ? "/llm/models/refresh" : "/llm/models", { method: refresh ? "POST" : "GET", sendKey: true, signal: mine.signal })
    .catch(() => ({ status: "unavailable", options: [], embedding_options: [] }))
    .then((data) => {
      if (controller !== mine) return;
      const until = data.status === "ok" && !data.stale ? Date.parse(data.expires_at) : Date.now() + 5000;
      catalog.set({ data, until, loading: false });
    });
}

function clearModels() {
  controller?.abort();
  controller = null;
  catalog.set({ data: null, until: 0, loading: false });
}

openaiKey.subscribe(clearModels);
let keyScope = null;
session.subscribe(() => {
  const info = session.get();
  const nextScope = JSON.stringify([info.google_user, info.personal_openai, info.server_openai, info.openai_key_revision]);
  if (nextScope === keyScope) return;
  keyScope = nextScope;
  clearModels();
});

/** 모델 목록. enabled 일 때만 (OpenAI 를 고른 화면에서만) 받는다. */
export function useModels(enabled = true) {
  const state = useStore(catalog);
  useEffect(() => { if (enabled) loadModels(); }, [enabled, state.data]);
  return state.data;
}

/** 모델 목록 상태 안내. kind: generation | embedding. 고를 모델이 있으면 빈 문자열. */
export function catalogMessage(data, kind = "generation") {
  if (!data) return "모델 목록을 불러오는 중…";
  if (data.status === "key_required") return "OpenAI API 키를 등록하면 모델을 고를 수 있습니다.";
  if (data.status === "denied") return "현재 OpenAI 키로 모델 목록에 접근할 수 없습니다.";
  if (data.status !== "ok") return "모델 목록을 불러오지 못했습니다. 모델명을 직접 입력하세요.";
  const options = kind === "embedding" ? data.embedding_options : data.options;
  return options.length ? "" : "조회된 모델이 없습니다. 모델명을 직접 입력하세요.";
}

export function catalogFreshness(data) {
  if (data?.status !== "ok") return catalogMessage(data);
  return data.stale ? `갱신에 실패했습니다. ${fmtTime(data.fetched_at)}에 조회한 목록을 표시합니다.`
    : `최근 갱신 ${fmtTime(data.fetched_at)} · 만료 ${fmtTime(data.expires_at)}`;
}

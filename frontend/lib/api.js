/** 서버 API 호출. 모든 요청은 /api 아래로 가고, 실패하면 서버가 준 문장을 담은 ApiError 를 던진다. */
import { createStore, useStore } from "./store.js";

const KEY_STORAGE = "rag-openai-api-key";

/** 접속 정보 (GET /session). 로그인이 끊기면 google_user 가 null 이 된다. */
export const session = createStore({ loaded: false, authentication_required: false, google_enabled: false,
  google_user: null, personal_openai: false, server_openai: false });

/** 로그인 없는 로컬 실행과 기존 탭에서 옮겨 올 키. */
function savedOpenAIKey() {
  try {
    sessionStorage.removeItem("rag-team-credential");
    return sessionStorage.getItem(KEY_STORAGE) || "";
  } catch {
    return "";
  }
}
export const openaiKey = createStore(savedOpenAIKey());

export function setOpenAIKey(value) {
  try {
    if (value) sessionStorage.setItem(KEY_STORAGE, value);
    else sessionStorage.removeItem(KEY_STORAGE);
  } catch { /* 상태는 이 화면에서 계속 쓴다. */ }
  openaiKey.set(value || "");
}

export const useSession = () => useStore(session);
export const useOpenAIKey = () => useStore(openaiKey);

export function useWorkingOpenAIKey() {
  const info = useSession();
  const tabKey = useOpenAIKey();
  return info.google_enabled ? Boolean(info.google_user && info.personal_openai) : Boolean(tabKey);
}

export function setPersonalOpenAIConfigured(configured) {
  session.set((prior) => ({
    ...prior,
    personal_openai: configured,
    openai_key_revision: (prior.openai_key_revision || 0) + 1,
  }));
}

export class ApiError extends Error {
  constructor(message, status, detail = null) {
    super(message);
    this.status = status;
    this.detail = detail;  // 서버가 준 detail (객체일 수 있다: 409 충돌의 current 등)
  }
}

/** 쿼리 문자열. 값이 없는(undefined·null·"") 항목은 보내지 않는다. 배열은 같은 이름을 여러 번 보낸다. */
export function qs(params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    for (const item of Array.isArray(value) ? value : [value]) search.append(key, String(item));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

function errorMessage(payload, status) {
  const detail = payload?.detail;
  if (Array.isArray(detail)) return detail.map((f) => (f.loc ? `${f.loc.join(".")}: ${f.msg}` : f.msg)).join(" · ");
  if (typeof detail?.message === "string" && detail.message) return detail.message;
  return typeof detail === "string" && detail ? detail : `요청에 실패했습니다 (HTTP ${status}).`;
}

/**
 * api("/runs", { query: { limit: 10 } })
 * options: method, body(JSON), query, signal, sendKey(작업용 OpenAI 키 사용), as: "json"|"blob"|"none", withTotal
 */
export async function api(path, { method = "GET", body, query, signal, sendKey = false, as = "json",
  withTotal = false, keepalive = false } = {}) {
  const headers = new Headers();
  if (sendKey) {
    const info = session.get();
    if (info.google_enabled) {
      headers.set("X-Use-Saved-OpenAI-Key", "1");
    } else if (info.loaded && openaiKey.get()) {
      headers.set("X-OpenAI-Api-Key", openaiKey.get());
    }
  }
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const requestBody = body === undefined ? undefined : JSON.stringify(body);
  const response = await fetch(`/api${path}${qs(query)}`, {
    method, headers, signal, cache: "no-store", body: requestBody,
    keepalive: keepalive && (!requestBody || new Blob([requestBody]).size <= 64_000),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    if (response.status === 401 && session.get().google_enabled) {
      session.set((s) => ({ ...s, google_user: null, personal_openai: false }));
    }
    throw new ApiError(errorMessage(payload, response.status), response.status, payload?.detail ?? null);
  }
  if (as === "none" || response.status === 204) return null;
  if (as === "blob") return response.blob();
  const data = await response.json();
  if (!withTotal) return data;
  const total = Number(response.headers.get("X-Total-Count") ?? NaN);
  return { data, total: Number.isFinite(total) ? total : data.length };
}

export const isAbort = (error) => error?.name === "AbortError";

export const documentPagePath = (file, page) => `/documents/${encodeURIComponent(file)}/pages/${page}`;

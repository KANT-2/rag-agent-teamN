/** 서버 API 호출. 모든 요청은 /api 아래로 가고, 실패하면 서버가 준 문장을 담은 ApiError 를 던진다. */
import { createStore, useStore } from "./store.js";
import { canonicalRequestKey, clearRequestCache, invalidateRequestKey, invalidateSignalRequests, readRequest } from "./request-cache.js";
export { invalidateSignalRequests };
export const invalidateApiCache = clearRequestCache;

/** 접속 정보 (GET /session). 로그인이 끊기면 google_user 가 null 이 된다. */
export const session = createStore({ loaded: false, authentication_required: false, google_enabled: false,
  google_user: null });

export const useSession = () => useStore(session);
export const sessionIdentity = googleUser => typeof googleUser==='string'?googleUser:(googleUser?.email||'local');

/** 서버 오류. 409 충돌처럼 본문에 detail 말고 다른 값이 있으면 그대로 붙인다 (예: error.current). */
class ApiError extends Error {
  constructor(message, status, payload = {}) {
    super(message);
    for (const [key, value] of Object.entries(payload && typeof payload === "object" ? payload : {})) {
      if (!["detail", "message", "status", "name", "stack"].includes(key)) this[key] = value;
    }
    this.status = status;
  }
}

/** 쿼리 문자열. 값이 없는(undefined, null, "") 항목은 보내지 않는다. 배열은 같은 이름을 여러 번 보낸다. */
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
  if (Array.isArray(detail)) return detail.map((f) => (f.loc ? `${f.loc.join(".")}: ${f.msg}` : f.msg)).join("  ");
  return typeof detail === "string" && detail ? detail : `요청에 실패했어요 (HTTP ${status}).`;
}

/** 서버 주소: apiUrl("/auth/google/login") → "/api/auth/google/login" (링크, 이미지 src 용) */
export const apiUrl = (path, query = {}) => `/api${path}${qs(query)}`;

function readLifetime(path) {
  if (/^\/(?:replays|records)\/[^/]+\/(?:content|vectors|rows|text|view)$/.test(path)) return 5 * 60 * 1000;
  if (/^\/(?:replays|records)(?:\/(?:summary|datasets|compare))?$/.test(path)) return 15 * 1000;
  return 0;
}

/** api("/records", { query: { limit: 10 } }) */
export async function api(path, { method = "GET", body, query, signal, as = "json", fresh = false, headers: suppliedHeaders } = {}) {
  const url = apiUrl(path, query);
  const read = method === "GET" && as === "json";
  if (method !== "GET" && method !== "HEAD") clearRequestCache();

  async function load(requestSignal) {
    const headers = new Headers(suppliedHeaders);
    if (body !== undefined) headers.set("Content-Type", "application/json");
    const response = await fetch(url, {
      method, headers, signal: requestSignal, cache: "no-store",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      if (response.status === 401) {
        clearRequestCache();
        if (session.get().google_enabled) session.set(s => ({ ...s, google_user: null, personal_openai: false }));
      }
      throw new ApiError(errorMessage(payload, response.status), response.status, payload);
    }
    if (as === "none" || response.status === 204) return null;
    return response.json();
  }

  const key = sessionIdentity(session.get().google_user) + " " + canonicalRequestKey(url);
  if (read && fresh) invalidateRequestKey(key);
  return readRequest(key, load, { signal, ttl: read ? readLifetime(path) : 0 });
}

export const isAbort = (error) => error?.name === "AbortError";

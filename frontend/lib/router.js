/** 일반 경로와 쿼리로 화면과 화면 안의 선택(문서, 쪽, Trace 등)을 나타낸다. */
import { useMemo, useState, useSyncExternalStore } from "react";

import { qs } from "./api.js";

const ROUTE_CHANGED = "route-changed";
const VIEW_PATHS = new Set(["/", "/home", "/records", "/compare", "/submission", "/jobs", "/settings"]);
let subscribers = 0;

function followLink(event) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest?.("a[href]");
  if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
  const url = new URL(link.getAttribute("href"), location.href);
  if (url.origin !== location.origin || url.hash || !VIEW_PATHS.has(url.pathname)) return;
  event.preventDefault();
  navigate(url.pathname + url.search);
}

function subscribe(listener) {
  if (subscribers++ === 0) document.addEventListener("click", followLink);
  window.addEventListener("popstate", listener);
  window.addEventListener(ROUTE_CHANGED, listener);
  return () => {
    if (--subscribers === 0) document.removeEventListener("click", followLink);
    window.removeEventListener("popstate", listener);
    window.removeEventListener(ROUTE_CHANGED, listener);
  };
}

/** 주소의 화면 이름과 값. 없는 화면 이름은 main.jsx 의 화면 목록이 걸러 낸다. */
function readRoute(path = location.href) {
  const url = new URL(path, location.origin);
  if (url.pathname === '/traces' && (url.searchParams.get('tab') === 'work' || url.searchParams.get('source') === 'index')) {
    return { view: 'jobs', params: new URLSearchParams(url.searchParams.get('trace') ? { trace: url.searchParams.get('trace') } : {}) };
  }
  return { view: url.pathname.replace(/^\/+|\/+$/g, "") || "home", params: url.searchParams };
}

/** 지금 화면과 주소 값. 주소가 바뀌면 다시 그린다. */
export function useRoute() {
  const path = useSyncExternalStore(subscribe, () => location.pathname + location.search);
  return readRoute(path);
}

/**
 * 화면 하나의 주소 값. 화면이 숨겨져 있는 동안(다른 화면을 보는 동안)에는 마지막으로 보던 값을 그대로 돌려줘,
 * 다른 화면의 주소 값 때문에 이 화면의 선택, 입력이 바뀌지 않게 한다.
 */
export function useScreenParams(active) {
  const { params } = useRoute();
  const query = params.toString();
  const [kept, setKept] = useState(query);
  if (active && kept !== query) setKept(query);
  const current = active ? query : kept;
  return useMemo(() => new URLSearchParams(current), [current]);
}

export const href = (view, params = {}) => `${view === "home" ? "/" : `/${view}`}${qs(params)}`;

export function navigate(path, { replace = false } = {}) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin || !VIEW_PATHS.has(url.pathname)) {
    location.assign(url.href);
    return;
  }
  const target = url.pathname + url.search;
  if (target === location.pathname + location.search) return;
  history[replace ? "replaceState" : "pushState"](null, "", target);
  window.dispatchEvent(new Event(ROUTE_CHANGED));
}

/** 지금 화면의 선택을 주소에 남긴다 (새로고침, 링크 공유용). 기록(뒤로 가기)은 늘리지 않는다. */
export function setRouteParams(updates) {
  const url = new URL(location.href);
  const params = url.searchParams;
  for (const [key, value] of Object.entries(updates)) {
    if (value === null || value === undefined || value === "" || value === false) params.delete(key);
    else params.set(key, String(value));
  }
  navigate(url.pathname + url.search, { replace: true });
}

/** Preserve other readers' selections when following evidence within one record. */
export function recordTabHref(id, tab, updates = {}) {
  const route = readRoute();
  const params = route.view === "records" && route.params.get("id") === id ? route.params : new URLSearchParams();
  const legacyKey = {questions: "questionSearch", chunks: "chunkSearch", stages: "stageSearch"}[params.get("tab")];
  if (legacyKey && params.has("q") && !params.has(legacyKey)) params.set(legacyKey, params.get("q"));
  params.delete("q");
  for (const [key, value] of Object.entries({id, tab, ...updates})) {
    if (value == null || value === "") params.delete(key);
    else params.set(key, String(value));
  }
  return "/records?" + params.toString();
}

export function chunkHref(id, chunkId, page) {
  return recordTabHref(id, "chunks", {chunkSearch: chunkId, chunk: null, chunkLevel: null,
    allChunkLevels: 1, chunkPage: page, chunkSource: null});
}

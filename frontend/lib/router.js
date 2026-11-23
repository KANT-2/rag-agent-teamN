/** 주소의 #화면?값=… 로 화면과 화면 안의 선택(문서·쪽·Trace 등)을 나타낸다. */
import { useMemo, useState, useSyncExternalStore } from "react";

import { qs } from "./api.js";

const ROUTE_CHANGED = "route-changed";

function subscribe(listener) {
  window.addEventListener("hashchange", listener);
  window.addEventListener(ROUTE_CHANGED, listener);
  return () => {
    window.removeEventListener("hashchange", listener);
    window.removeEventListener(ROUTE_CHANGED, listener);
  };
}

/** 주소의 화면 이름과 값. 없는 화면 이름은 main.jsx 의 화면 목록이 걸러 낸다. */
export function parseHash(hash = location.hash) {
  const [viewPart, query] = hash.replace(/^#/, "").split("?");
  return { view: viewPart || "home", params: new URLSearchParams(query || "") };
}

/** 지금 화면과 주소 값. 주소가 바뀌면 다시 그린다. */
export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => location.hash);
  return parseHash(hash);
}

/**
 * 화면 하나의 주소 값. 화면이 숨겨져 있는 동안(다른 화면을 보는 동안)에는 마지막으로 보던 값을 그대로 돌려줘,
 * 다른 화면의 주소 값 때문에 이 화면의 선택·입력이 바뀌지 않게 한다.
 */
export function useScreenParams(active) {
  const { params } = useRoute();
  const query = params.toString();
  const [kept, setKept] = useState(query);
  if (active && kept !== query) setKept(query);
  const current = active ? query : kept;
  return useMemo(() => new URLSearchParams(current), [current]);
}

export const href = (view, params = {}) => `#${view}${qs(params)}`;

export function navigate(view, params = {}) {
  location.hash = href(view, params);
}

/** 지금 화면의 선택을 주소에 남긴다 (새로고침·링크 공유용). 기록(뒤로 가기)은 늘리지 않는다. */
export function setRouteParams(updates, { notify = true } = {}) {
  const { view, params } = parseHash();
  for (const [key, value] of Object.entries(updates)) {
    if (value === null || value === undefined || value === "" || value === false) params.delete(key);
    else params.set(key, String(value));
  }
  const query = params.toString();
  const hash = `#${view}${query ? `?${query}` : ""}`;
  if (hash === location.hash) return;
  history.replaceState(null, "", hash);
  if (notify) window.dispatchEvent(new Event(ROUTE_CHANGED));
}

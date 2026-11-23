/** 작은 전역 상태: React 밖(API 호출 등)에서도 읽고 쓰고, 컴포넌트는 useStore 로 구독한다. */
import { useSyncExternalStore } from "react";

export function createStore(initial) {
  let value = initial;
  const listeners = new Set();
  return {
    get: () => value,
    set(next) {
      value = typeof next === "function" ? next(value) : next;
      for (const listener of listeners) listener();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export function useStore(store) {
  return useSyncExternalStore(store.subscribe, store.get);
}

/** 브라우저 저장소를 못 쓰는 환경(사생활 보호 모드 등)에서도 화면은 그대로 돌게 한다. */
export function readStorage(storage, key, fallback) {
  try {
    const raw = storage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function writeStorage(storage, key, value) {
  try {
    if (value === undefined || value === null) storage.removeItem(key);
    else storage.setItem(key, JSON.stringify(value));
  } catch { /* 저장하지 못하면 기억하지 않는다 */ }
}

/** A bounded, session-local cache for read requests. Every consumer receives its own value. */
const values = new Map();
const pending = new Map();
const signalKeys = new WeakMap();
const MAX_ENTRIES = 96;
let generation = 0;

const clone = value => value == null ? value : structuredClone(value);
const aborted = () => new DOMException("요청이 취소되었습니다.", "AbortError");

export function canonicalRequestKey(url) {
  const [path, query = ""] = url.split("?");
  const params = new URLSearchParams(query);
  params.sort();
  return path + (params.size ? "?" + params.toString() : "");
}

export function clearRequestCache() {
  generation++;
  values.clear();
  pending.clear();
}

export function invalidateRequestKey(key) {
  values.delete(key);
  pending.delete(key);
}

export function invalidateSignalRequests(signal) {
  for (const key of signalKeys.get(signal) || []) invalidateRequestKey(key);
}

function remember(signal, key) {
  if (!signal) return;
  const keys = signalKeys.get(signal) || new Set();
  keys.add(key);
  signalKeys.set(signal, keys);
}

function startRead(key, load, ttl) {
  const epoch = generation;
  const controller = new AbortController();
  const entry = { controller, users: new Set(), settled: false };
  pending.set(key, entry);
  entry.promise = Promise.resolve()
    .then(() => load(controller.signal))
    .then(value => {
      if (!controller.signal.aborted && generation === epoch && pending.get(key) === entry) {
        values.delete(key);
        values.set(key, { value, expires: Date.now() + ttl });
        while (values.size > MAX_ENTRIES) values.delete(values.keys().next().value);
      }
      return value;
    })
    .finally(() => {
      entry.settled = true;
      if (pending.get(key) === entry) pending.delete(key);
    });
  return entry;
}

function subscribe(key, entry, signal) {
  return new Promise((resolve, reject) => {
    const token = {};
    entry.users.add(token);
    const cleanup = () => {
      entry.users.delete(token);
      signal?.removeEventListener("abort", cancel);
    };
    const cancel = () => {
      if (!entry.users.has(token)) return;
      cleanup();
      reject(aborted());
      if (!entry.users.size && !entry.settled) {
        entry.controller.abort();
        if (pending.get(key) === entry) pending.delete(key);
      }
    };
    signal?.addEventListener("abort", cancel, { once: true });
    entry.promise.then(value => {
      if (!entry.users.has(token)) return;
      cleanup();
      resolve(clone(value));
    }, error => {
      if (!entry.users.has(token)) return;
      cleanup();
      reject(error);
    });
  });
}

export function readRequest(key, load, { signal, ttl = 0 } = {}) {
  if (signal?.aborted) return Promise.reject(aborted());
  if (!ttl) return load(signal);
  remember(signal, key);
  const saved = values.get(key);
  if (saved) {
    values.delete(key);
    if (saved.expires > Date.now()) {
      values.set(key, saved);
      return Promise.resolve(clone(saved.value));
    }
  }
  const entry = pending.get(key);
  const shared = entry && !entry.controller.signal.aborted ? entry : startRead(key, load, ttl);
  return subscribe(key, shared, signal);
}

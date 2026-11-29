/** 시간, 크기, 지표와 사람 이름을 화면에 표시한다. */
import { METRICS } from "./labels.js";

/** 11/20 06:44 */
export function fmtTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "";
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const NICKNAME_ADJECTIVES = "느긋한 부지런한 다정한 따뜻한 차분한 씩씩한 온화한 상냥한 명랑한 든든한 지혜로운 호기심많은 반가운 친절한 활기찬 평온한 꼼꼼한 용감한 밝은 산뜻한 너그러운 사려깊은 신중한 포근한".split(" ");
const NICKNAME_ANIMALS = "수달 고래 토끼 사슴 여우 다람쥐 펭귄 돌고래 코알라 판다 알파카 고양이 강아지 참새 부엉이 두루미 물개 바다표범 기린 코끼리 거북 나비 종달새 백조".split(" ");
function labelHash(label) {
  let hash = 2166136261;
  for (const byte of new TextEncoder().encode(label)) hash = Math.imul(hash ^ byte, 16777619) >>> 0;
  return hash;
}
let memberNames = new Map();
export function setMemberNames(members) {
  memberNames = new Map(members.map((member) => [member.account, member.display_name]));
}
export const creatorLabel = (record = {}) => {
  const owner = typeof record === "string" ? record : record?.created_by || record?.owner;
  if (!owner) return "기록 없음";
  if (owner.startsWith("submission:")) return "공식 제출 배치";
  if (memberNames.has(owner)) return memberNames.get(owner);
  // 새 기록을 받은 직후에도 서버와 같은 조합을 표시한다. 팀 중복은 서버 저장값이 우선한다.
  const i = labelHash(owner.trim().toLowerCase()) % (NICKNAME_ADJECTIVES.length * NICKNAME_ANIMALS.length);
  return `${NICKNAME_ADJECTIVES[Math.floor(i / NICKNAME_ANIMALS.length)]} ${NICKNAME_ANIMALS[i % NICKNAME_ANIMALS.length]}`;
};
const IDENTITY_FIELDS = new Set(["owner", "created_by", "updated_by", "saved_by", "activated_by", "finished_by", "email"]);
/** 화면의 JSON 미리보기에서도 내부 실행자 식별자는 닉네임으로 보여 준다. */
export const displayIdentity = (key, value) => IDENTITY_FIELDS.has(key) && typeof value === "string" ? creatorLabel(value) : value;
export function avatarSwatch(nickname) {
  return labelHash(nickname) % 6;
}

export function sizeLabel(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** 한글 마지막 글자에 받침이 있는지 (조사 이/가 고르기) */
function hasFinalConsonant(word) {
  const code = String(word).trim().slice(-1).charCodeAt(0) - 0xac00;
  return code >= 0 && code <= 11171 && code % 28 !== 0;
}

export const subjectParticle = (word) => `${word}${hasFinalConsonant(word) ? "이" : "가"}`;

/** A commit author or sync requester does not prove who authenticated the push. */
export function pusherLabel(record) {
  return record?.attribution?.pusher_verified && record.attribution.pusher
    ? (record.attribution.provider==='github'?`GitHub @${record.attribution.pusher}`:creatorLabel(record.attribution.pusher)) : '푸시한 사람 확인 불가';
}

export const fmtPercent = ratio => `${(ratio * 100).toFixed(1)}%`;
export const durationLabel = ms => ms >= 1000 ? `${(ms / 1000).toFixed(1)}초` : `${Number(ms).toFixed(1)} ms`;

const OUTCOME_LABELS = {
  hold: "보류", adopt: "채택", reject: "기각", partial: "일부 개선",
  ok: "완료", done: "완료", failed: "실패", inconclusive: "추가 확인",
};
const MISSING_PAGE_LABELS = { error: "누락되면 실행 중단", keep: "원래 결과 유지", skip: "건너뛰기" };
const SECTION_PATH_LABELS = { source: "문서에 기록된 경로 사용", infer: "본문에서 추정" };

export function formatValue(value, key = "") {
  if (value === null || value === undefined || value === "") return "—";
  if (["status", "decision", "verdict"].includes(key)) return OUTCOME_LABELS[value] || value;
  if (["missing_pages", "unmatched_files"].includes(key)) return MISSING_PAGE_LABELS[value] || value;
  if (key === "section_path_policy") return SECTION_PATH_LABELS[value] || value;
  if (typeof value === "boolean") return value ? "예" : "아니오";
  if (typeof value === "number") return value.toLocaleString("ko", { maximumFractionDigits: 5 });
  if (Array.isArray(value) && value.every(v => typeof v !== "object")) return value.join(", ");
  return String(displayIdentity(key, value));
}

// Known rate families also have legacy and all-attempt variants. Counts such as cache_hits retain their unit.
const RATIO_METRIC = /(?:^|_)(?:rate(?:_|$)|(?:hit|recall|mrr|ndcg)@\d+|(?:accuracy|coverage|precision|hit|recall|mrr|ndcg)(?:_avg)?$)/;
const LOWER_IS_BETTER = /latency|warmup|cost|tokens|error|unsupported|mismatch|abstention|abstain/;
export const metricOf = (key) => METRICS.find((m) => m.key === key)
  || { key, label: key, higher: !LOWER_IS_BETTER.test(key), unit: /_ms(_|$)/.test(key) ? "ms" : undefined,
    ratio: !key.startsWith("n_") && RATIO_METRIC.test(key) };

export function fmtMetric(key, value) {
  if (value === null || value === undefined || value === "") return "–";
  const meta = metricOf(key);
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (meta.unit === "ms") return `${Math.round(n).toLocaleString("ko")} ms`;
  if (meta.unit === "$") return `$${n.toFixed(4)}`;
  if (meta.ratio) return fmtPercent(n);
  return n.toLocaleString("ko", { maximumFractionDigits: 3 });
}

/** 개선이면 "up", 악화면 "down", 같거나 비교 불가면 "" */
export function deltaDirection(key, delta) {
  if (!Number.isFinite(Number(delta)) || Number(delta) === 0) return "";
  const better = metricOf(key).higher ? delta > 0 : delta < 0;
  return better ? "up" : "down";
}

export function fmtDelta(key, delta) {
  if (delta === null || delta === undefined) return "";
  const n = Number(delta);
  if (!Number.isFinite(n)) return "";
  const meta = metricOf(key);
  if (meta.ratio) {
    const sign = n > 0 ? "+" : n < 0 ? "−" : "±";
    return `${sign}${(Math.abs(n) * 100).toLocaleString("ko", { minimumFractionDigits: 1, maximumFractionDigits: 3 })}%p`;
  }
  if (n === 0) return "±0";
  const text = meta.unit === "ms" ? `${Math.round(Math.abs(n))} ms` : meta.unit === "$" ? `$${Math.abs(n).toFixed(4)}`
    : Math.abs(n) < 1 ? Math.abs(n).toFixed(3) : Math.abs(n).toLocaleString("ko");
  return `${n > 0 ? "+" : "−"}${text}`;
}

export const shortSha = (sha) => (sha ? sha.slice(0, 10) : "-");

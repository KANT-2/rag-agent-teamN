/** 숫자, 시간, 크기를 화면 문자열로. 값이 없으면 "-". */
const missing = (v) => v === null || v === undefined || Number.isNaN(Number(v));

export function fmtMs(ms) {
  return missing(ms) ? "-" : `${Math.round(Number(ms)).toLocaleString("ko")} ms`;
}

/** 짧게: 830ms  1.2s  14s */
export function fmtShort(ms) {
  if (missing(ms)) return "-";
  const n = Number(ms);
  if (n < 1000) return `${Math.round(n)}ms`;
  return `${(n / 1000).toFixed(n < 10000 ? 1 : 0)}s`;
}

/** 11/20 06:44 */
export function fmtTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "";
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export const fmtRatio = (v) => (missing(v) ? "-" : Number(v).toFixed(3));
export const fmtCount = (n) => (missing(n) ? "-" : Number(n).toLocaleString("ko"));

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
// 이 색들은 흰 글자와 WCAG AA 대비(4.5:1 이상)를 충족한다.
const AVATAR_COLORS = ["#0A6B4C", "#2457A6", "#6A4FB0", "#8B4168", "#795126", "#35616C"];
export function avatarColor(nickname) {
  return AVATAR_COLORS[labelHash(nickname) % AVATAR_COLORS.length];
}

export function sizeLabel(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** "intfloat/multilingual-e5-small" → "multilingual-e5-small" */
export const shortModel = (name) => String(name || "").split("/").pop();

/** 한글 마지막 글자에 받침이 있는지 (조사 이/가 고르기) */
function hasFinalConsonant(word) {
  const code = String(word).trim().slice(-1).charCodeAt(0) - 0xac00;
  return code >= 0 && code <= 11171 && code % 28 !== 0;
}

export const subjectParticle = (word) => `${word}${hasFinalConsonant(word) ? "이" : "가"}`;

/** 캐시 결과({단계: {hit, saved_ms}})를 한 줄로 */
export function cacheSummaryText(cacheMap) {
  if (!Object.keys(cacheMap || {}).length) return null;
  const used = Object.values(cacheMap).filter((c) => c.hit !== null && c.hit !== undefined);
  if (!used.length) return "캐시 안 씀";
  const hits = used.filter((c) => c.hit);
  const saved = hits.reduce((sum, c) => sum + (c.saved_ms || 0), 0);
  return hits.length ? `캐시 적중 ${hits.length}/${used.length}단계  약 ${fmtShort(saved)} 절약`
    : `캐시 미적중 (${used.length}단계 저장)`;
}

/** Remove old automatic copy IDs from display titles; originals stay in stored data. */
export const displayName=value=>(value || '').replace(/\u00b7/g,' ').replace(/\s{2,}/g,' ').trim();
export const workLabel=name=>displayName((name || '새 작업').replace(/\s*\((?:작업[^a-f0-9]*)?[a-f0-9]{8,} 복사본\)/gi,'').replace(/^A 기준\s*\u00b7\s*/,''));

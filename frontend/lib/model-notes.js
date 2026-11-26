/** 모델, 검증이 남긴 메모를 사람이 읽는 말로. 예전 기록(영어, ms)도 같은 말로 보여 준다. */
const seconds = ms => `${(Number(ms) / 1000).toFixed(1)}초`;
const RULES = [
  [/^model rejected temperature; retried without it$/i, () => '이 모델은 temperature 설정을 받지 않아서, 빼고 다시 요청했어요.'],
  [/^캐시된 응답 \(처음 생성 ([\d.]+) ?ms\)$/, (_, ms) => `전에 만든 같은 답을 다시 썼어요. 처음 만들 때는 ${seconds(ms)} 걸렸어요.`],
  [/^finish_reason=length/i, () => '답이 출력 한도에 닿아 중간에 끊겼을 수 있어요. 최대 출력 토큰을 늘려 보세요.'],
];
export function friendlyNote(note) {
  const text = String(note ?? '').trim();
  for (const [pattern, say] of RULES) { const match = text.match(pattern); if (match) return say(...match); }
  return text;
}
export const friendlyNotes = notes => (Array.isArray(notes) ? notes : notes ? [notes] : []).map(friendlyNote).filter(Boolean);

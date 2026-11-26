/** Match Hit@5's actual scored denominator; never count failed retrievals as hits. */
export function metricStory(experiment, comparison) {
  const summary = experiment.summary || {};
  const n = summary.n_retrieval_scored ?? (summary.n_errors ? null : summary.n_questions);
  const hit = summary['hit@5'];
  if (!Number.isFinite(n) || !Number.isFinite(hit) || n <= 0) return ['채점이 끝나면 정답 쪽을 찾은 질문 수를 보여 드려요.'];
  const count = Math.round(n * hit);
  const messages = [`채점한 질문 ${n}개 중 ${count}개에서 정답 쪽을 5위 안에 찾았어요 (Hit@5 ${hit.toFixed(2)}).`];
  if (summary.n_errors) messages.push(`오류가 난 질문 ${summary.n_errors}개는 이 비율에서 빠져 있어요.`);
  if(Number.isFinite(summary['mrr@10']))messages.push(`첫 정답 근거가 앞 순위에 있을수록 올라가는 점수는 ${summary['mrr@10'].toFixed(2)}예요. 1에 가까울수록 좋아요.`);
  if(Number.isFinite(summary['page_ndcg@5']))messages.push(`정답 쪽을 앞쪽에 모은 정도는 100점 만점에 ${(summary['page_ndcg@5']*100).toFixed(1)}점이에요.`);
  else if(Number.isFinite(summary['ndcg@5']))messages.push(`조각 순서로 본 참고 점수는 ${summary['ndcg@5'].toFixed(2)}예요. 같은 쪽을 나누는 방식의 영향도 받아요.`);
  if (!comparison || experiment.status !== 'done' || comparison.status !== 'done') return messages;
  const other = comparison.summary || {};
  const otherN = other.n_retrieval_scored ?? (other.n_errors ? null : other.n_questions);
  if (summary.n_errors || other.n_errors || (experiment.dataset_version && comparison.dataset_version && experiment.dataset_version !== comparison.dataset_version) || otherN !== n || comparison.dataset_name !== experiment.dataset_name ||
      JSON.stringify(comparison.notes?.questions || []) !== JSON.stringify(experiment.notes?.questions || []) ||
      !Number.isFinite(other['hit@5'])) {
    messages.push('질문이나 채점 수가 다르거나 오류가 있어서 승자를 정하지 않았어요.'); return messages;
  }
  const delta = count - Math.round(n * other['hit@5']);
  const arm = item => item.notes?.comparison?.position === 1 ? 'B' : item.notes?.comparison?.position === 0 ? 'A' : item.name;
  messages.push(delta === 0 ? '두 설정이 정답 쪽을 찾은 질문 수가 같아요. 무승부예요.' : `${arm(delta > 0 ? experiment : comparison)}가 ${arm(delta > 0 ? comparison : experiment)}보다 질문 ${Math.abs(delta)}개를 더 맞혔어요. ${arm(delta > 0 ? experiment : comparison)}가 이겼어요.`);
  return messages;
}

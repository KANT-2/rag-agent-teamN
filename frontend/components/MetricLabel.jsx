const METRIC_INFO = {
 'hit@1':['Hit@1','첫 번째 검색 결과에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다.'],
 'hit@5':['Hit@5','상위 5개 검색 결과 안에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다.'],
 'hit@10':['Hit@10','상위 10개 검색 결과 안에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다.'],
 'mrr@10':['MRR@10','첫 정답 근거가 얼마나 앞에 나오는지 나타냅니다. 1위는 1, 2위는 0.5, 10위 밖은 0으로 평균을 냅니다. 높을수록 좋습니다.'],
 'recall@10':['Recall@10','필요한 정답 근거 중 상위 10개 검색 결과에서 찾은 비율입니다. 높을수록 좋습니다.'],
 'page_ndcg@10':['Page nDCG@10','정답 페이지를 검색 결과의 앞쪽에 배치했는지 평가한 점수입니다. 0~1 사이이며 높을수록 좋습니다.'],
 'context_evidence_complete_rate':['근거 충족률','답변에 전달한 최종 근거가 질문에 필요한 근거를 모두 포함한 비율입니다. 높을수록 좋습니다.'],
 'citation_valid_rate':['인용 유효율','답변이 인용한 문서와 페이지가 유효한 비율입니다. 높을수록 좋습니다.'],
 'unsupported_answer_rate':['근거 없는 답변','제공한 근거로 뒷받침하지 못하는 답변의 비율입니다. 낮을수록 좋습니다.'],
 'abstention_on_answerable_rate':['불필요한 답변 거절','답할 수 있는 질문에서 답변을 거절한 비율입니다. 낮을수록 좋습니다.'],
 'latency_p50_ms':['응답 시간 P50','응답 시간의 중앙값입니다. 전체 질문의 절반은 이 시간 안에 처리됐습니다. 낮을수록 빠릅니다.'],
 'cost_avg_usd':['문항당 비용','질문 하나를 처리하는 데 든 평균 API 비용입니다. 미국 달러 기준입니다.'],
};
export function MetricLabel({metric,label,className=''}) {
 const info=METRIC_INFO[metric];
 if(!info)return <span className={className}>{label||metric}</span>;
 return <button type="button" className={`metric-label ${className}`} data-tip={info[1]} aria-label={`${info[0]} 설명`} aria-describedby="shared-tooltip">{label||info[0]}<svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor"/><path d="M8 7v4M8 4.5v.5" stroke="currentColor" strokeWidth="1.4"/></svg></button>;
}

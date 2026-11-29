import { MetricLabel } from "./MetricLabel.jsx";
import { useToast } from "./feedback.jsx";
import { Button, Panel, Tag, Track } from "./ui.jsx";
import { api } from "../lib/api.js";
import { deltaDirection, fmtDelta, fmtMetric, fmtTime, metricOf } from "../lib/format.js";
import { useAction } from "../lib/hooks.js";
import { fieldLabel, fieldUnit, metricHelp, METRICS, reproductionLabel } from "../lib/labels.js";

export function ReproductionTag({ state }) {
  const tone = { reproduced: "ok", reproducing: "info", failed: "err", diverged: "err" }[state];
  return <Tag tone={tone}>{reproductionLabel(state)}</Tag>;
}

function sampleLabel(key, value, metrics, samples) {
  const [count, total] = samples?.[key] || [];
  if (total && count != null && (count / total).toFixed(4) === Number(value).toFixed(4)) {
    return `${count.toLocaleString("ko")} / ${total.toLocaleString("ko")}문항`;
  }
  if (key === "latency_p50_ms" && total) return `${total.toLocaleString("ko")}문항 중앙값`;
  if (["mrr@10", "recall@10"].includes(key) && metrics.n_retrieval_scored != null) {
    return `${metrics.n_retrieval_scored.toLocaleString("ko")}문항 평균`;
  }
  return "";
}

export function MetricCards({ metrics, overview = false, coverage, samples, baseline }) {
  metrics = metrics || {};
  const primary = METRICS.filter(metric => metrics[metric.key] != null).slice(0, overview ? 6 : 8);
  const values = primary.length
    ? primary.map(({ key, label }) => ({ key, label, value: metrics[key] }))
    : Object.entries(overview ? metrics : {})
      .filter(([key, value]) => typeof value === "number" && !/cache|tokens|cost|version/.test(key))
      .slice(0, 6)
      .map(([key, value]) => ({ key, label: metricHelp(key)?.label || fieldLabel(key), value }));
  if (!values.length) return overview ? <Panel className="missing-metrics"><strong>핵심 지표</strong> 기록되지 않음</Panel> : null;
  return <div className={"metric-grid"+(overview ? " overview-metrics" : "")} role="group" aria-label="핵심 지표">{values.map(({ key, label, value }) => {
    const percentage = metricOf(key).ratio;
    const delta = Number.isFinite(value) && Number.isFinite(baseline?.[key]) ? value - baseline[key] : null;
    const direction = deltaDirection(key, delta);
    const coverageHelp = key === "context_evidence_complete_rate" && coverage
      ? `전체 ${coverage.total}문항 중 최종 문맥을 평가한 ${coverage.scored}문항 기준입니다.` : "";
    return <article key={key}>
      <MetricLabel metric={key} label={overview ? label : undefined} detail={coverageHelp}/>
      <strong>{fmtMetric(key, value)}{fieldUnit(key) && <small> {fieldUnit(key)}</small>}</strong>
      {baseline && <small className={direction ? `delta-${direction}` : "muted"}>
        <span aria-hidden="true">Δ </span><span className="sr-only">기준 대비 </span>{delta == null ? "기준값 미기록" : fmtDelta(key,delta)}
      </small>}
      {overview && <><small className="metric-sample">{sampleLabel(key,value,metrics,samples)}</small>
        {percentage ? <Track className="metric-meter" value={Number(value)} max={1}/> : <span aria-hidden="true" className="metric-meter-space"/>}
      </>}
    </article>;
  })}</div>;
}

export function RecordResult({ record }) {
  if (record.metrics?.["hit@5"] != null) {
    return <div className="inline-metrics">{["hit@5", "context_evidence_complete_rate"]
      .filter(key => record.metrics[key] != null)
      .map(key => <span key={key}><MetricLabel metric={key}/><strong>{fmtMetric(key, record.metrics[key])}</strong></span>)}</div>;
  }
  const cases = record.metrics?.n_cases || record.metrics?.n_questions || record.cases;
  return <div className="result-description">{cases ? `${cases.toLocaleString("ko")}문항 분석` : "저장된 분석 결과"}
    <small>{record.kind === "attachment" ? "비교표·관찰·분석 자료" : "문항별 실행 결과"}</small>
  </div>;
}

export function SyncStatus({ last, onSync }) {
  const toast = useToast();
  const [sync, { busy }] = useAction(async () => {
    try {
      const result = await api("/replays/sync", { method: "POST" });
      toast(`새 기록 ${result.added.length}개를 확인했습니다.`);
      onSync();
    } catch (error) {
      toast(error.message, true);
    }
  });
  return <div className="sync-status">
    <span className={`connection-dot ${last?.error ? "is-error" : ""}`}/>
    <span>{last?.error ? "저장소 동기화 확인 필요" : last?.finished_at ? `${fmtTime(last.finished_at)} 동기화` : "저장소 연결 확인 중"}</span>
    <Button size="small" busy={busy} onClick={sync}>새 기록 확인</Button>
    {last?.error && <details><summary>오류 상세</summary><p>{last.error}</p></details>}
  </div>;
}

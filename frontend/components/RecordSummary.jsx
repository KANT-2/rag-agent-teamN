import { useState } from "react";
import { MetricLabel } from "./MetricLabel.jsx";
import { useToast } from "./feedback.jsx";
import { Button, Tag } from "./ui.jsx";
import { api } from "../lib/api.js";
import { fmtPercent, fmtTime } from "../lib/format.js";
import { reproductionLabel } from "../lib/labels.js";

export function ReproductionTag({ state, detailed = false }) {
  const className = state === "reproduced" ? "tag-ok" : ["failed", "diverged"].includes(state) ? "tag-err" : "";
  return <Tag className={className}>{reproductionLabel(state, { detailed })}</Tag>;
}

export function RecordResult({ record }) {
  if (record.metrics?.["hit@5"] != null) {
    return <div className="inline-metrics">{["hit@5", "context_evidence_complete_rate"]
      .filter(key => record.metrics[key] != null)
      .map(key => <span key={key}><MetricLabel metric={key}/><strong>{fmtPercent(record.metrics[key])}</strong></span>)}</div>;
  }
  const cases = record.metrics?.n_cases || record.metrics?.n_questions || record.cases;
  return <div className="result-description">{cases ? `${cases.toLocaleString("ko")}문항 분석` : "저장된 분석 결과"}
    <small>{record.kind === "attachment" ? "비교표·관찰·분석 자료" : "문항별 실행 결과"}</small>
  </div>;
}

export function SyncStatus({ last, onSync }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  async function sync() {
    setBusy(true);
    try {
      const result = await api("/replays/sync", { method: "POST" });
      toast(`새 기록 ${result.added.length}개를 확인했습니다.`);
      onSync();
    } catch (error) {
      toast(error.message, true);
    } finally {
      setBusy(false);
    }
  }
  return <div className="sync-status">
    <span className={`connection-dot ${last?.error ? "is-error" : ""}`}/>
    <span>{last?.error ? "저장소 동기화 확인 필요" : last?.finished_at ? `${fmtTime(last.finished_at)} 동기화` : "저장소 연결 확인 중"}</span>
    <Button className="btn btn-sm" busy={busy} onClick={sync}>새 기록 확인</Button>
    {last?.error && <details><summary>오류 상세</summary><p>{last.error}</p></details>}
  </div>;
}

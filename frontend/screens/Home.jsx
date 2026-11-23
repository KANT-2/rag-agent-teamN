/** 개요: 저장소 현황, 최근 실행 기준 파이프라인 상태, 최근 질의, 실험 성능, 작업 큐, 캐시. */
import { useState } from "react";

import { ColumnChart, PairBar } from "../components/charts.jsx";
import { useConfirm, useToast } from "../components/feedback.jsx";
import { Empty, Loading, Row, Status, Tag } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtCount, fmtMs, fmtRatio, fmtShort, fmtTime, sizeLabel } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { jobProgress, useJobs } from "../lib/jobs.js";
import { CACHE_STAGE_LABELS, JOB_KIND_LABELS, indexLabel, statusLabel } from "../lib/labels.js";
import { indexes as indexList } from "../lib/resources.js";
import { href, navigate } from "../lib/router.js";
import { BuildIndexDialog } from "./BuildIndexDialog.jsx";

const JOB_COLORS = { done: "var(--good)", running: "var(--s1)", queued: "var(--idle)", failed: "var(--crit)" };
const RETRIEVAL_STAGES = ["query_processing", "query_embedding", "dense_retrieval", "bm25_retrieval", "rrf_fusion", "reranking"];

function nodeState(stages) {
  const states = stages.map((stage) => stage.status);
  if (states.includes("error")) return "state-error";
  if (states.includes("running")) return "state-running";
  return states.includes("ok") ? "state-ok" : "";
}

function PipeNode({ to, step, title, meta, tip = null, state = "" }) {
  return (
    <a href={to} className={`pipe-node ${state}`.trim()}>
      <span className="pipe-step">{step}</span>
      <strong>{title}</strong>
      <span className="pipe-meta" data-tip={tip || undefined}>{meta}</span>
    </a>
  );
}

/** 오프라인(PDF·인덱스)과 최근 실행(검색·생성·검증)의 상태 */
function PipelineStatus({ overview, indexes, latestRun, stages }) {
  const index = latestRun?.index_version
    ? indexes.find((item) => item.index_version === latestRun.index_version)
    : indexes.find((item) => item.status === "ready") || indexes[0];
  const generation = stages.find((s) => s.stage_name === "llm_generation");
  const validation = stages.find((s) => s.stage_name === "citation_validation");
  const tokens = latestRun?.summary?.tokens;
  const indexState = { ready: "state-ok", building: "state-running", failed: "state-error" }[index?.status] || "";
  return (
    <section className="block" aria-label="파이프라인 상태">
      <div className="block-head">
        <h2>파이프라인</h2>
        <span className="mono small faint" data-tip={latestRun?.question || undefined}>
          {latestRun ? `최근 실행 기준 · ${fmtTime(latestRun.created_at)}` : "실행 기록 없음"}
        </span>
      </div>
      <div className="pipeline">
        <span className="pipe-group pipe-group-offline">오프라인</span>
        <span className="pipe-group pipe-group-online">온라인 · 최근 실행</span>
        <PipeNode to="#pdf" step="1" title="PDF 처리" meta={`${overview.documents ?? 0}개 문서`}
                  state={overview.documents ? "state-ok" : ""} />
        <PipeNode to="#playground" step="2" title="인덱스" tip={index?.index_version} state={indexState}
                  meta={index ? `${indexLabel(index, indexes)} · ${fmtCount(index.chunk_count ?? 0)}청크` : "인덱스 없음"} />
        <PipeNode to="#playground" step="3" title="검색"
                  meta={latestRun ? `${latestRun.summary?.n_results ?? "-"}건 검색` : "질의 실행에서 시작"}
                  state={nodeState(stages.filter((s) => RETRIEVAL_STAGES.includes(s.stage_name)))} />
        <PipeNode to="#playground" step="4" title="답변 생성" state={nodeState(generation ? [generation] : [])}
                  meta={!latestRun ? "-" : generation
                    ? `${fmtShort(generation.duration_ms)}${tokens?.[0] != null ? ` · ${tokens[0]}→${tokens[1]} tok` : ""}` : "생성 안 함"} />
        <PipeNode to={latestRun?.trace_id ? href("traces", { trace: latestRun.trace_id }) : "#traces"} step="5" title="인용 검증"
                  state={nodeState(validation ? [validation] : [])}
                  meta={latestRun ? statusLabel(latestRun.summary?.validation || validation?.status || "-") : "-"} />
      </div>
    </section>
  );
}

function RecentRuns({ runs, indexes }) {
  return (
    <section className="block" aria-label="최근 질문 실행">
      <div className="block-head">
        <h2>최근 질의</h2>
        <a href="#traces" className="small">Trace 전체</a>
      </div>
      {runs.length ? (
        <>
          <ColumnChart label="최근 실행별 총 소요 시간" items={[...runs].reverse().map((run) => ({
            value: run.total_ms, err: run.status === "error",
            tip: `${run.question || "질문 없음"}\n${fmtTime(run.created_at)} · ${statusLabel(run.status)} · ${fmtMs(run.total_ms)}`
              + `${run.summary?.validation ? ` · ${statusLabel(run.summary.validation)}` : ""}`,
            onClick: () => navigate("traces", { trace: run.trace_id || "" }),
          }))} />
          <div className="chart-caption" aria-hidden="true"><span>← 이전</span><span>최근 →</span></div>
        </>
      ) : <Empty>아직 실행한 질의가 없습니다.</Empty>}
      <ul className="rows compact">
        {runs.slice(0, 5).map((run) => (
          <Row key={run.run_id} title={run.question || "질문 없음"} href={href("traces", { trace: run.trace_id || "" })}
               aside={<Tag className={run.status === "error" ? "tag-err" : ""}>{fmtShort(run.total_ms)}</Tag>}
               meta={[fmtTime(run.created_at), indexes.length > 1 ? indexLabel(indexes.find((i) => i.index_version === run.index_version), indexes) : null,
                 run.summary?.validation ? statusLabel(run.summary.validation) : null].filter(Boolean).join(" · ")} />
        ))}
      </ul>
    </section>
  );
}

/** 데이터셋 하나를 골라 그 안에서 Hit@5 상위 8개 실험 */
function ExperimentChart({ experiments }) {
  const scored = experiments.filter((e) => e.summary?.["hit@5"] != null);
  const datasets = [...new Set(scored.map((e) => e.dataset_name))];
  const [chosen, setChosen] = useState(null);
  const dataset = datasets.includes(chosen) ? chosen : datasets[0];
  const top = scored.filter((e) => e.dataset_name === dataset)
    .sort((a, b) => b.summary["hit@5"] - a.summary["hit@5"] || (b.summary["mrr@10"] ?? 0) - (a.summary["mrr@10"] ?? 0))
    .slice(0, 8);
  const sameName = (name) => top.filter((e) => e.name === name).length > 1;
  return (
    <section className="block" aria-label="실험 성능">
      <div className="block-head">
        <h2>실험별 검색 성능</h2>
        {datasets.length > 1 && (
          <label className="inline-label small">데이터셋
            <select value={dataset} onChange={(e) => setChosen(e.target.value)}>
              {datasets.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </label>
        )}
      </div>
      {top.length > 0 && (
        <div className="legend"><span><i />Hit@5</span><span><i className="b" />MRR@10</span><span className="faint">상위 8개</span></div>
      )}
      <div className="hbars">
        {top.length ? top.map((e) => (
          <PairBar key={e.experiment_id} wide max={1} a={e.summary["hit@5"]} b={e.summary["mrr@10"]}
                   label={sameName(e.name) ? `${e.name} · ${fmtTime(e.created_at)}` : e.name}
                   tip={`${e.name} · ${fmtTime(e.created_at)} (${e.dataset_name})\nHit@5 ${fmtRatio(e.summary["hit@5"])} · MRR@10 ${fmtRatio(e.summary["mrr@10"])}`}
                   onClick={() => navigate("experiments", { exp: e.experiment_id })} />
        )) : <div className="chart-empty">완료된 실험이 없습니다.</div>}
      </div>
    </section>
  );
}

export function JobRow({ job }) {
  const progress = jobProgress(job.progress);
  const running = progress && job.status === "running";
  return (
    <Row title={JOB_KIND_LABELS[job.kind] || job.kind} tip={job.job_id} status={job.status}
         meta={[fmtTime(job.created_at), job.error || (running ? `${progress.done}/${progress.total}` : job.progress)].filter(Boolean).join(" · ")}
         bar={running ? { pct: progress.done / progress.total * 100, tip: `${progress.done}/${progress.total} 진행` } : null} />
  );
}

function JobQueue({ jobs, counts }) {
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  const order = ["running", "queued", "failed", "done"].filter((k) => counts[k]);
  const active = jobs.filter((j) => j.status === "running" || j.status === "queued");
  const rest = jobs.filter((j) => j.status !== "running" && j.status !== "queued");
  return (
    <section className="block" aria-label="작업 큐">
      <div className="block-head">
        <h2>작업 큐</h2>
        <span className="mono small faint">{total ? `전체 ${fmtCount(total)}건` : ""}</span>
      </div>
      {total ? (
        <div className="form-stack">
          <div className="stack-bar" role="img" aria-label={order.map((k) => `${statusLabel(k)} ${counts[k]}`).join(", ")}>
            {order.map((k) => <span key={k} style={{ flex: counts[k], background: JOB_COLORS[k] }} data-tip={`${statusLabel(k)} ${counts[k]}건`} />)}
          </div>
          <div className="legend">
            {order.map((k) => <span key={k}><i style={{ background: JOB_COLORS[k] }} />{statusLabel(k)} {fmtCount(counts[k])}</span>)}
          </div>
        </div>
      ) : <Empty>대기 중인 작업이 없습니다.</Empty>}
      <ul className="rows compact">{[...active, ...rest].slice(0, 4).map((job) => <JobRow key={job.job_id} job={job} />)}</ul>
    </section>
  );
}

function CacheBlock() {
  const confirm = useConfirm();
  const toast = useToast();
  const { data, error, reload } = useAsync((signal) => api("/cache", { signal }), []);
  const clear = async (stage, label, entries) => {
    const what = stage ? `'${label}' 캐시 ${fmtCount(entries)}개` : "모든 캐시";
    if (!await confirm({ title: "캐시 비우기", message: `${what}를 비울까요? 인덱스·실행 기록·산출물은 그대로 둡니다.`, ok: "비우기" })) return;
    try {
      const res = await api("/cache", { method: "DELETE", query: { stage } });
      toast(`${stage ? label : "전체"} 캐시 ${fmtCount(res.deleted)}개를 비웠습니다.`);
      reload();
    } catch (err) {
      toast(`캐시를 비우지 못했습니다: ${err.message}`, true);
    }
  };
  const summary = (c) => `${fmtCount(c.entries)}개 · ${sizeLabel(c.bytes)} · 적중 ${fmtCount(c.hits)}회 · 약 ${fmtShort(c.saved_ms)} 절약`
    + `${c.saved_cost ? ` · $${c.saved_cost.toFixed(4)} 절약` : ""}`;
  const total = data?.total;
  return (
    <section className="block" aria-label="캐시">
      <div className="block-head">
        <h2>캐시</h2>
        {total?.entries > 0 && <button type="button" className="btn btn-quiet btn-sm" onClick={() => clear(null, "전체", 0)}>모두 비우기</button>}
      </div>
      <p className="small faint">
        {error ? `캐시 정보를 불러오지 못했습니다: ${error.message}` : total ? (total.entries ? summary(total) : "쌓인 캐시가 없습니다.") : ""}
      </p>
      <ul className="rows compact">
        {(data?.stages || []).filter((st) => st.entries).map((st) => {
          const label = CACHE_STAGE_LABELS[st.stage] || st.stage;
          return (
            <Row key={st.stage} title={label} tip={st.stage} meta={summary(st)}
                 aside={<button type="button" className="btn btn-quiet btn-sm" aria-label={`${label} 캐시 비우기`}
                                onClick={() => clear(st.stage, label, st.entries)}>비우기</button>} />
          );
        })}
      </ul>
    </section>
  );
}

export function Home({ active }) {
  const { finished } = useJobs();
  const [building, setBuilding] = useState(false);
  const { data, error, loading, reload } = useAsync(async (signal) => {
    const [overview, indexes, runs, experiments] = await Promise.all([
      api("/overview", { signal }),
      api("/indexes", { signal }).catch(() => []),
      api("/runs", { query: { limit: 24, source: "manual" }, signal }).catch(() => []),
      api("/experiments", { query: { compact: true }, signal }).catch(() => []),
    ]);
    const latest = runs[0];
    const stages = latest?.trace_id ? await api(`/traces/${encodeURIComponent(latest.trace_id)}`, { signal }).catch(() => []) : [];
    return { overview, indexes, runs, experiments, stages };
  }, [finished], { enabled: active });

  return (
    <Loading as="section" busy={loading && !data} className="view-section">
      <header className="page-head">
        <h1 tabIndex={-1}>개요</h1>
        <div className="actions">
          <button type="button" className="btn" onClick={() => setBuilding(true)}>인덱스 빌드…</button>
          <button type="button" className="btn" onClick={() => { indexList.reload(); reload(); }}>새로고침</button>
        </div>
      </header>
      <Status error={error} loading={loading}>{loading ? "불러오는 중" : ""}</Status>
      {data && (
        <>
          <dl className="stat-row" aria-label="저장소 현황">
            <div><dt>PDF 문서</dt><dd>{data.overview.documents ?? 0}</dd></div>
            <div><dt>인덱스 버전</dt><dd>{data.overview.indexes ?? 0}</dd></div>
            <div><dt>실험</dt><dd>{data.overview.experiments ?? 0}</dd></div>
            <div><dt>질문 실행</dt><dd>{data.overview.runs ?? 0}</dd></div>
          </dl>
          <PipelineStatus overview={data.overview} indexes={data.indexes} latestRun={data.runs[0]} stages={data.stages} />
          <div className="overview-grid">
            <RecentRuns runs={data.runs} indexes={data.indexes} />
            <div className="form-stack">
              <ExperimentChart experiments={data.experiments} />
              <JobQueue jobs={data.overview.jobs || []} counts={data.overview.job_counts || {}} />
              <CacheBlock />
            </div>
          </div>
        </>
      )}
      {building && <BuildIndexDialog onClose={() => setBuilding(false)} />}
    </Loading>
  );
}

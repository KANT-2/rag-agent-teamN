/**
 * 팀 작업 큐(인덱스 빌드·실험 실행) 지켜보기. 실행 중인 작업이 있으면 5초마다 확인하고,
 * 끝난 작업은 알림을 띄우고 결과가 바뀌었을 수 있는 목록을 다시 받는다.
 */
import { api } from "./api.js";
import { subjectParticle } from "./format.js";
import { JOB_KIND_LABELS } from "./labels.js";
import { refreshAfterJob } from "./resources.js";
import { createStore, useStore } from "./store.js";

/** active: 대기·실행 중인 작업, finished: 지금까지 끝난 작업 수 (화면이 다시 불러올 때 쓰는 신호) */
const watch = createStore({ active: [], finished: 0 });
const known = new Map();
let timer = 0;
let running = false;
let rerun = false;
let notify = () => {};

export const useJobs = () => useStore(watch);

/** 끝난 작업을 알릴 함수 (toast) */
export function onJobFinished(show) {
  notify = show;
}

/** "[1/1] 2/6 smoke-02" 같은 진행 문구에서 마지막 x/y */
export function jobProgress(text) {
  const all = [...String(text || "").matchAll(/(\d+)\s*\/\s*(\d+)/g)];
  if (!all.length) return null;
  const [, done, total] = all[all.length - 1];
  return Number(total) > 0 ? { done: Number(done), total: Number(total) } : null;
}

function schedule(ms) {
  clearTimeout(timer);
  if (ms) timer = setTimeout(pollJobs, ms);
}

export async function pollJobs() {
  if (running) { rerun = true; return; }
  running = true;
  try {
    const jobs = await api("/jobs", { query: { limit: 30 } });
    let finished = 0;
    for (const job of jobs) {
      const before = known.get(job.job_id);
      if ((before === "queued" || before === "running") && (job.status === "done" || job.status === "failed")) {
        finished += 1;
        const subject = subjectParticle(JOB_KIND_LABELS[job.kind] || job.kind);
        notify(job.status === "done" ? `${subject} 끝났습니다.`
          : `${subject} 실패했습니다${job.error ? `: ${String(job.error).slice(0, 80)}` : "."}`, job.status !== "done");
      }
      known.set(job.job_id, job.status);
    }
    const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
    if (finished) refreshAfterJob();
    watch.set((s) => ({ active, finished: s.finished + finished }));
    schedule(active.length ? 5000 : 0);
  } catch (error) {
    schedule(error.status !== 401 && known.size ? 15000 : 0);
  } finally {
    running = false;
    if (rerun) { rerun = false; schedule(1); }
  }
}

/** 방금 넣은 작업을 기억해 두고 바로 확인을 시작한다 */
export function watchJob(jobId) {
  if (jobId) known.set(jobId, "queued");
  pollJobs();
}

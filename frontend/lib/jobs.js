/**
 * 팀 작업 큐(인덱스 빌드·실험 실행) 지켜보기. 실행 중인 작업이 있으면 5초마다 확인하고,
 * 끝난 작업은 알림을 띄우고 결과가 바뀌었을 수 있는 목록을 다시 받는다.
 */
import { api } from "./api.js";
import { subjectParticle } from "./format.js";
import { JOB_KIND_LABELS } from "./labels.js";
import { refreshAfterJob } from "./resources.js";
import { createStore, useStore } from "./store.js";

export function isJobActive(job) {
  return job?.status === "queued" || job?.status === "running";
}

/** A stopped job needs attention before ongoing work; retain one fixed badge slot. */
export function queueBadge(counts = {}) {
  const active=(counts.running || 0)+(counts.queued || 0), failed=counts.failed || 0;
  const count=failed || active;
  return {state:failed?'failed':active?'active':'idle', text:count>99?'99+':count?String(count):'',
    label:`작업 큐, ${failed?`멈춘 작업 ${failed}개, `:''}진행 중 ${active}개`};
}

/**
 * 작업 진행 {message, completed, total} → 막대로 그릴 수 있으면 { done, total }, 아니면 null.
 * completed·total 이 없으면 "[1/1] 2/6 smoke-02" 같은 문구의 마지막 x/y 를 쓴다 (실험 실행).
 */
export function jobProgress(progress) {
  if (progress?.total > 0 && progress.completed != null) return { done: progress.completed, total: progress.total };
  const all = [...String(progress?.message || "").matchAll(/(\d+)\s*\/\s*(\d+)/g)];
  if (!all.length) return null;
  const [, done, total] = all[all.length - 1];
  return Number(total) > 0 ? { done: Number(done), total: Number(total) } : null;
}

function finishedMessage(job) {
  const subject = subjectParticle(JOB_KIND_LABELS[job.kind] || job.kind);
  return job.status === "done" ? `${subject} 끝났어요.`
    : `${subject} 실패했어요${job.error ? `: ${String(job.error).slice(0, 80)}` : "."}`;
}

/** 작업 큐 감시기. 상태(store)와 확인 타이머를 이 안에만 둔다. */
function createJobWatcher() {
  /** active: 대기·실행 중인 작업, finished: 지금까지 끝난 작업 수 (화면이 다시 불러올 때 쓰는 신호) */
  const store = createStore({ active: [], counts: {}, finished: 0 });
  const known = new Map();
  const listeners = new Set();
  const poll = { timer: 0, running: false, again: false };

  function schedule(ms) {
    clearTimeout(poll.timer);
    if (ms) poll.timer = setTimeout(check, ms);
  }

  async function check() {
    if (poll.running) { poll.again = true; return; }
    poll.running = true;
    try {
      const [jobs, counts] = await Promise.all([api("/jobs", { query: { limit: 500, include_personal: true } }), api("/jobs/summary").catch(()=>null)]);
      let finished = 0;
      for (const job of jobs) {
        const before = known.get(job.job_id);
        if ((before === "queued" || before === "running") && (job.status === "done" || job.status === "failed")) {
          finished += 1;
          for (const listener of listeners) listener(finishedMessage(job), job.status !== "done");
        }
        known.set(job.job_id, job.status);
      }
      const active = jobs.filter(isJobActive);
      if (finished) refreshAfterJob();
      store.set((s) => ({ active, counts:counts || {running:active.length,failed:jobs.filter(job=>job.status==='failed').length}, finished: s.finished + finished }));
      schedule(active.length ? 5000 : 15000);
    } catch (error) {
      schedule(error.status !== 401 && known.size ? 15000 : 0);
    } finally {
      poll.running = false;
      if (poll.again) { poll.again = false; schedule(1); }
    }
  }

  return {
    store,
    check,
    /** 방금 넣은 작업을 기억해 두고 바로 확인을 시작한다 */
    watch(jobId) {
      if (jobId) known.set(jobId, "queued");
      check();
    },
    /** 끝난 작업 알림 받기 (message, isError). 돌려준 함수를 부르면 그만 받는다. */
    onFinished(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

const watcher = createJobWatcher();

export const useJobs = () => useStore(watcher.store);
export const pollJobs = watcher.check;
export const watchJob = watcher.watch;
export const onJobFinished = watcher.onFinished;

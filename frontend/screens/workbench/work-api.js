import { STAGE_SETTING_LABELS } from "../../lib/labels.js";
import { api, qs } from "../../lib/api.js";

export const WORK_PAGE_SIZE = 8;
/** 실행해 결과를 저장하는 단계 (그 밖의 단계는 설정만 고르고 테스트한다) */
export const RUN_STAGES = new Set(["parse", "chunking", "embed", "generation"]);

export function workHref(workId, stage = null, { page = null, offset = 0, filename = null } = {}) {
  return `#rag-work${qs({ work: workId, stage, filename, page, offset: offset || null })}`;
}

export function workPath(workId, stage = null) {
  return `/rag-work/${encodeURIComponent(workId)}${stage ? `/steps/${encodeURIComponent(stage)}` : ""}`;
}

export function workPageImage(workId, page, filename) {
  return `/api${workPath(workId)}/pages/${page}/image${qs({ filename })}`;
}

export function workJobActive(job) {
  return job?.status === "queued" || job?.status === "running";
}

export function workJobText(job) {
  const stage = STAGE_SETTING_LABELS[job.stage];
  if (job.status === "failed") return `${stage} 실행 실패 · ${job.error}`;
  if (job.status === "done") return `${stage} 실행 완료`;
  if (job.status === "cancelled") return `${stage} 실행 취소됨`;
  if (job.cancel_requested) return `${stage} 취소 중`;
  const { message, completed, total } = job.progress;
  return `${stage} · ${message}${total > 0 && completed != null ? ` (${completed}/${total})` : ""}`;
}

export async function fetchWorkResult(workId, stage, offset, page, filename, signal) {
  const limit = stage === "parse" ? 1 : WORK_PAGE_SIZE;
  const get = (from) => api(`${workPath(workId, stage)}${qs({
    preview: true, pdf_page: page, filename, offset: from, limit,
  })}`, { signal });
  let detail = await get(offset);
  const total = Math.max(detail.result?.total || 0, detail.baseline?.total || 0);
  const last = Math.max(0, Math.floor((total - 1) / limit) * limit);
  if (offset > last) {
    offset = last;
    detail = await get(offset);
  }
  return { detail, offset };
}

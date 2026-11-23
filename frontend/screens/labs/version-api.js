import { api } from "../../lib/api.js";

const POLL_INTERVAL = 1500;

export async function saveDataVersion(stage, body) {
  const { job_id: id } = await api(`/data/versions/${stage}`, { method: "POST", body, sendKey: stage === "embedding" });
  const path = `/data/versions/jobs/${encodeURIComponent(id)}`;
  let failures = 0;
  while (true) {
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL));
    let job;
    try {
      job = await api(path);
      failures = 0;
    } catch (error) {
      failures += 1;
      if (failures >= 3 || (error.status != null && error.status < 500)) throw error;
      continue;
    }
    if (job.status === "done") return job.result;
    if (job.status === "failed") throw new Error(job.error || "버전을 저장하지 못했습니다.");
  }
}

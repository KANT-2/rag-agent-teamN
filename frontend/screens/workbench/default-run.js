import { api } from '../../lib/api.js';
import { plain } from '../../lib/glossary.js';
import { workPath } from './work-api.js';
/** Existing revision-checked endpoints and queue own each execution. Never retry POST automatically. */
export async function runDefaults({ workId, workflow, question, signal, onWork, onStage }) {
  let work = await api(workPath(workId), { signal });
  let stoppedAt = 'parse';
  const executable = new Set(['parse','chunking','embed','generation']);
  try {
    for (const stage of workflow) {
      signal.throwIfAborted();
      stoppedAt = stage.key;
      if (work.completed.includes(stage.key)) continue;
      onStage(stage.key);
      if (!executable.has(stage.key)) {
        work = await api(`${workPath(workId,stage.key)}/config`, { method:'PUT', body:{config:stage.config, revision:work.revision}, signal });
        onWork(work);
        continue;
      }
      // Answer generation executes validation too, so its default must be saved first.
      if (stage.key === 'generation' && !work.completed.includes('validation')) {
        const validation = workflow.find(item => item.key === 'validation');
        if (validation) {
          work = await api(`${workPath(workId,'validation')}/config`, { method:'PUT', body:{config:validation.config,revision:work.revision},signal });
          onWork(work);
        }
      }
      const started = await api(`${workPath(workId,stage.key)}/start`, {
        method:'POST', body:{config:stage.config, revision:work.revision, ...(stage.key === 'generation' ? { question } : {})},
        sendKey: ['embed','generation'].includes(stage.key), signal,
      });
      onWork({ ...work, job:started });
      while (true) {
        await new Promise((resolve,reject) => {
          const abort = () => { clearTimeout(timer); reject(signal.reason); };
          const timer = setTimeout(() => { signal.removeEventListener('abort',abort); resolve(); },1200);
          signal.addEventListener('abort',abort,{once:true});
          if (signal.aborted) abort();
        });
        work = await api(workPath(workId), { signal });
        onWork(work);
        if (work.job?.job_id !== started.job_id) throw new Error('다른 실행이 시작됐어요. 현재 결과를 확인해 주세요.');
        if (work.job.status === 'failed' || work.job.status === 'cancelled') throw new Error(work.job.error || '실행을 멈췄어요.');
        if (work.job.status === 'done') break;
      }
    }
    return work;
  } catch (error) {
    if (signal.aborted) throw signal.reason;
    const failure = new Error(`${plain(stoppedAt)}역에서 멈췄어요. ${error.message}`, { cause:error });
    failure.stage = stoppedAt;
    failure.status = error.status;
    throw failure;
  }
}

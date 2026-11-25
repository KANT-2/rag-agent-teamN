import { BeginnerTour } from "../components/BeginnerTour.jsx";
import { Term } from "../components/Glossary.jsx";
import { Field, TextInput } from "../components/form.jsx";
import { useState } from "react";
import { Avatar } from "../components/Avatar.jsx";
import { TransitMap } from "../components/TransitMap.jsx";
import { Button, LoadState, ScreenTitle, Status } from "../components/ui.jsx";
import { api, useSession, useWorkingOpenAIKey } from "../lib/api.js";
import { creatorLabel, fmtCount, fmtTime, sizeLabel } from "../lib/format.js";
import { useAction, useAsync, usePoll } from "../lib/hooks.js";
import { useHomeQuestion } from "../lib/home-question.js";
import { jobProgress, useJobs, watchJob } from "../lib/jobs.js";
import { href } from "../lib/router.js";

const seconds = (ms) => ms == null ? "—" : (ms / 1000).toFixed(1);
const keyMissing = (error) => /(?:key|키).*(?:없|설정|필요|missing|required|not set)|(?:missing|invalid|no).*(?:key|credential)|401|403/i.test(error || "");
const safeError = (message) => String(message || "실행을 마치지 못했어요.").replace(/[\w.+-]+@[\w.-]+\.[\w-]+/g, (email) => creatorLabel(email));

function Evidence({ validation }) {
  const text = validation === "valid" ? "근거 확인됨" : validation === "insufficient_evidence" ? "근거가 부족해요"
    : validation ? "근거를 확인해 주세요" : "찾은 문단만 도착했어요";
  return <span className={validation === "valid" ? "evidence-ok" : ""}>{validation === "valid" ? "✓ " : ""}{text}</span>;
}

function Arrivals({ data, tab, setTab }) {
  const counts = data?.arrival_counts || {};
  const runs = data?.arrivals?.[tab] || [];
  return <section className="home-arrivals" aria-labelledby="arrivals-title">
    <div className="arrivals-head"><h2 id="arrivals-title">최근 도착한 답</h2>
      <div className="arrival-tabs" role="group" aria-label="답변 출처">
        <button type="button" className="btn" aria-pressed={tab === "manual"} onClick={() => setTab("manual")}>직접 물어본 것 <span className="transit-number">{fmtCount(counts.manual || 0)}</span></button>
        <button type="button" className="btn" aria-pressed={tab === "submission"} onClick={() => setTab("submission")}>공식 제출 <span className="transit-number">{fmtCount(counts.submission || 0)}</span></button>
      </div>
    </div>
    {runs.length ? <ul className="arrival-list">{runs.map((run) => <li key={run.run_id}>
      <a className="arrival-row" href={href("traces", { trace: run.trace_id })}>
        <span className="route-badge" aria-label="질문 노선">질</span>
        <span className="arrival-question">{run.question}</span>
        <span className="arrival-duration"><strong className="transit-number">{seconds(run.total_ms)}</strong><span>초</span></span>
        <span className="arrival-meta"><span>{creatorLabel(run)}</span><time className="transit-number" dateTime={run.created_at}>{fmtTime(run.created_at)}</time><Evidence validation={run.summary?.validation} /></span>
      </a>
    </li>)}</ul> : <div className="arrival-empty"><strong>{tab === "manual" ? "아직 직접 출발한 질문이 없어요" : "공식 제출 답변이 아직 도착하지 않았어요"}</strong>
      <p>{tab === "manual" ? "위 입력칸에 질문을 적고 질문하기를 누르면, 질문이 초록 노선을 따라가 여기에 답으로 도착해요." : "공식 제출을 활성화하고 질문을 받으면 여기에 답변을 모아 보여 드려요."}</p>
      {tab === "manual" ? <button type="button" className="btn" onClick={() => setTab("submission")}>공식 제출 답변 보기</button> : <a className="btn" href={href("submission")}>공식 제출 확인하기</a>}
    </div>}
    {runs.length > 0 && <a className="arrival-all" href={href("traces", { source: tab })}>실행 기록에서 {fmtCount(counts[tab] || 0)}개 모두 보기</a>}
  </section>;
}

function Failure({ job, old = false, onRetried }) {
  const [retry, retryState] = useAction(async () => {
    if (job.retry.kind === "index") {
      const result = await api("/indexes", { method: "POST", sendKey: true, body: { config: job.retry.config, user: "local" } });
      watchJob(result.job_id);
      onRetried();
      return;
    }
    if (job.retry.kind === "submission_index") {
      const work = await api(`/rag-work/${encodeURIComponent(job.retry.work_id)}`);
      const result = await api("/submissions/index", { method: "POST", sendKey: true,
        body: { work_id: job.retry.work_id, revision: work.revision } });
      watchJob(result.job_id);
      onRetried();
      return;
    }
    if (job.retry.kind === "shared_results") {
      const result = await api("/indexes/from-results", { method: "POST", body: job.retry.sources });
      watchJob(result.job_id);
      onRetried();
      return;
    }
    const { work_id, stage } = job.retry;
    const base = `/rag-work/${encodeURIComponent(work_id)}`;
    const detail = await api(`${base}/steps/${encodeURIComponent(stage)}/config`);
    const result = await api(`${base}/steps/${encodeURIComponent(stage)}/start`, { method: "POST", sendKey: true,
      body: { revision: detail.revision, config: detail.config, question: job.retry.question, sources: job.retry.sources } });
    watchJob(result.job_id);
    onRetried();
  });
  const key = keyMissing(job.error);
  const station = job.station || { key: "embedding", name: "검색용 변환" };
  const screen = ["generation"].includes(station.key) ? "rag-work" : station.key === "validation" ? "traces" : station.key;
  return <li className={old ? "old-failure" : "operation-failure"}>
    {!old && <span className="operation-line prep">멈춤</span>}
    <div><strong>{station.name}역에서 멈췄어요</strong>
      <p>{creatorLabel(job)} 님 작업이 <time dateTime={job.updated_at}>{fmtTime(job.updated_at)}</time>에 멈췄어요. {key ? "사용할 수 있는 OpenAI 키가 없어서예요. 설정에서 키를 넣어 주세요." : `${safeError(job.error)} 이 단계의 설정과 입력을 확인해 주세요.`}</p>
      <div className="actions">{key && <a className="btn" href={href("settings")}>키 넣기</a>}
        {job.retry && <Button className="btn operation-retry" busy={retryState.busy} onClick={retry}>다시 실행</Button>}
        {!key && <a className="operation-link" href={href(screen, job.work_id ? { work: job.work_id, stage: job.stage } : {})}>이 단계 확인하기</a>}
      </div><Status error={retryState.error} /></div>
  </li>;
}

function Operations({ data, reload }) {
  const [oldOpen, setOldOpen] = useState(false);
  const submission = data?.submission;
  const jobs = data?.active_jobs || [];
  return <section className="operation-board" aria-labelledby="operations-title">
    <h2 id="operations-title">운행 정보</h2>
    <ul>
      <li className="submission-operation"><span className="operation-line">질문</span><div>
        <strong>{submission ? submission.finished_at ? "공식 제출 운행을 마쳤어요" : "공식 제출 운행 중" : "공식 제출을 준비해 주세요"}</strong>
        <p>{submission ? <>{submission.work_name}. {creatorLabel(submission.activated_by)} 님이 <time dateTime={submission.activated_at}>{fmtTime(submission.activated_at)}</time>에 시작했어요.
          {data.submission_typical_ms != null && <> 보통 <span className="transit-number">{seconds(data.submission_typical_ms)}</span>초 걸려요.</>}
          {submission.finished_at && <> {fmtTime(submission.finished_at)}에 마쳤어요.</>}</> : <>데이터를 준비한 뒤 공식 제출에서 사용할 색인을 골라 주세요. <a className="operation-link" href={href("submission")}>공식 제출 확인하기</a></>}</p>
      </div></li>
      {jobs.map((job) => { const progress = jobProgress(job.progress); return <li className="active-operation" key={job.job_id}>
        <strong>{job.status === "queued" ? "출발을 기다리고 있어요" : "작업이 이동하고 있어요"}</strong>
        <p>{creatorLabel(job)} 님. {job.progress?.message}{progress && <span className="transit-number"> ({progress.done}/{progress.total})</span>}</p>
      </li>; })}
      {(data?.failures || []).map((job) => <Failure key={job.job_id} job={job} onRetried={reload} />)}
      {data && !data.failures?.length && <li className="operation-normal">오늘 멈춘 작업이 없어요.</li>}
      {data?.old_failure_count > 0 && <li className="old-failures"><button type="button" aria-expanded={oldOpen} aria-controls="old-failures-list" onClick={() => setOldOpen(!oldOpen)}>
        어제 멈춘 작업 {fmtCount(data.old_failure_count)}건 <span aria-hidden="true">{oldOpen ? "−" : "+"}</span></button>
        <div id="old-failures-list" hidden={!oldOpen}><p>24시간이 지난 작업이에요. 최근 5건까지 보여 드려요.</p><ul>{data.old_failures.map((job) => <Failure key={job.job_id} job={job} old />)}</ul></div>
      </li>}
    </ul>
  </section>;
}

export function Home({ active }) {
  const sess = useSession();
  const key = useWorkingOpenAIKey();
  const { finished } = useJobs();
  const [question, setQuestion] = useState("");
  // 직접 물어본 답이 없으면 공식 제출 답을 먼저 보여 준다. 사용자가 탭을 고르면 그 선택을 따른다.
  const [chosenTab, setTab] = useState(null);
  const request = useAsync((signal) => api("/overview", { signal }), [finished], { enabled: active });
  const data = request.data;
  const tab = chosenTab ?? (!data?.arrival_counts?.manual && data?.arrival_counts?.submission ? "submission" : "manual");
  usePoll(request, active && data?.active_jobs?.length, 5000);
  const [ask, asking] = useHomeQuestion((result) => {
    setTab("manual");
    if (!result.error) request.set((prior) => ({ ...prior,
      arrival_counts: { ...prior.arrival_counts, manual: (prior.arrival_counts?.manual || 0) + 1 },
      arrivals: { ...prior.arrivals, manual: [{ ...result, created_by: sess.profile?.account || "local", created_at: new Date().toISOString(),
        summary: { validation: result.validation?.status } }, ...(prior.arrivals?.manual || [])].slice(0, 5) },
    }));
    request.reload();
  });
  const total = (data?.arrival_counts?.manual || 0) + (data?.arrival_counts?.submission || 0);
  const route = data?.route;
  const cache = data?.cache;
  return <section id="view-home" className="transit-home">
    <BeginnerTour active={active} />
    <section className="transit-hero" aria-labelledby="home-title">
      <div><ScreenTitle id="home-title">질문이 답이 되기까지</ScreenTitle><p>매뉴얼 문서는 파란 노선을 타고 준비되고, 질문은 초록 노선을 타요. 둘은 찾아보기역에서 만나요.</p></div>
      <form className="home-question-form" onSubmit={(event) => { event.preventDefault(); if (route && question.trim()) ask(question.trim(), route.index_version); }}>
        <Field label="매뉴얼에 물어볼 내용"><TextInput id="home-question" value={question} onChange={(event) => setQuestion(event.target.value)} required maxLength={2000}
          placeholder="예: MFC-L2800DW 토너 카트리지 교체 방법" disabled={asking.busy} aria-describedby="home-route" /></Field>
        <Button type="submit" className="btn home-ask" busy={asking.busy} disabled={!route}>질문하기</Button>
        <p id="home-route">{route ? <>{route.source === "submission" ? `공식 제출 노선(${route.name})` : "최신 색인 노선"}으로 찾아요. {key || sess.server_openai ? "OpenAI 키를 사용할 수 있어요." : <>키를 넣기 전에는 단어로 검색해 찾은 문단을 보여 드려요. <a href={href("settings")}>키 넣기</a></>}</> : <>아직 준비된 색인이 없어요. <a href={href("embedding")}>검색용 변환 시작하기</a></>}</p>
        {(asking.busy || asking.error || asking.result) && <div className="home-question-status" aria-live="polite">{asking.busy && "질문이 초록 노선을 따라가고 있어요."}<Status error={asking.error}>{asking.result && "답이 도착했어요. 최근 도착한 답에서 근거와 실행 기록을 확인해 주세요."}</Status></div>}
      </form>
    </section>
    <LoadState loading={request.loading && !data} error={request.error} retry={request.reload}>노선 운행 정보를 불러오고 있어요.</LoadState>
    <TransitMap failures={data?.station_failures} answers={total} submissionAnswers={data?.arrival_counts?.submission} experiments={data?.experiments} best={data?.best_experiment} />
    <div className="transit-columns"><Arrivals data={data} tab={tab} setTab={setTab} />
      <aside className="transit-side" aria-label="운행과 팀 정보"><Operations data={data} reload={request.reload} />
        <section className={`comparison-card ${data?.experiments ? "open" : ""}`} aria-labelledby="comparison-title">
          <h2 id="comparison-title">{data?.experiments ? "비교 노선이 열렸어요" : "비교 노선은 개통 전이에요"}</h2>
          <p>조각 나누기역에서 설정을 두 갈래로 나눠 같은 질문 세트를 돌리면, 어느 쪽이 정답 쪽을 더 잘 찾는지 점수로 나와요.</p>
          {data?.best_experiment && <p className="best-comparison">최고 <Term name="hit5">Hit@5</Term> <strong className="transit-number">{(data.best_experiment.hit_at_5 * 100).toFixed(1)}%</strong><span>{data.best_experiment.name}</span></p>}
          <a href={href("experiments", data?.experiments ? {} : {new:"chunks"})} className="btn">{data?.experiments ? "비교 결과 보기" : "첫 비교 만들기"}</a>
        </section>
        <section className="crew" aria-labelledby="crew-title"><h2 id="crew-title">함께 타는 사람</h2><ul>{(sess.members || []).map((member) => <li key={member.account}><Avatar name={member.display_name} />{member.display_name}{member.account === sess.profile?.account && <span>나</span>}</li>)}</ul>
          <p>닉네임은 형용사와 동물 이름을 조합해 정해지고, 설정에서 바꿀 수 있어요.</p></section>
        <p className="home-cache">{cache?.entries ? <>중간 결과 <span className="transit-number">{sizeLabel(cache.bytes)}</span>를 저장해 두어서 같은 작업을 다시 할 때 약 <span className="transit-number">{seconds(cache.saved_ms || 0)}</span>초를 아꼈어요. </> : "같은 작업의 중간 결과를 저장해서 다음 실행 시간을 아껴요. "}<a href={href("settings")}>설정에서 관리</a></p>
      </aside>
    </div>
  </section>;
}

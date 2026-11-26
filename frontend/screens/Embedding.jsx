import { FlowStrip } from '../components/FlowStrip.jsx';
import { EmbeddingLearning } from "../components/EmbeddingLearning.jsx";
import { useAsync } from "../lib/hooks.js";
import { api } from "../lib/api.js";
import { DataNav } from '../components/DataNav.jsx';
import { StageIntro } from "../components/Glossary.jsx";
import { glossary } from "../lib/glossary.js";
import { useEffect, useState } from "react";
import { Button, ScreenTitle, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { Field, Select } from "../components/form.jsx";
import { CatalogFilter, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { CatalogTable, LabCatalogSection, routeVersion, useLabCatalog } from "./labs/LabCatalog.jsx";
import { EmbeddingConfigDialog } from "./embedding/EmbeddingConfigDialog.jsx";
import { EmbeddingResultDialog } from "./embedding/EmbeddingResultDialog.jsx";
import { SharedIndexDialog } from "./SharedIndexDialog.jsx";
import { useJobs } from "../lib/jobs.js";

const FILTERS = { model: "", status: "", from: "", to: "" };
const KINDS = new Set(["version", "work", "index"]);
const COLUMNS = ["문서명", "청킹 버전", "모델", "차원", "벡터 수", "생성 시각", "상태", "버전", "진행 상황"];

function SourceLinks({ sources = [] }) {
  if (!sources.length) return "—";
  return sources.map((source) => <a key={`${source.kind}-${source.record_id}`}
    href={href("chunking", { kind: source.kind, version: source.record_id })}
    aria-label={`청킹 버전 ${source.record_id}`}><code>{source.record_id}</code></a>);
}

export function Embedding({ active }) {
  const { params } = useRoute();
  const catalog = useLabCatalog("/data/versions/embedding", FILTERS, active);
  const { creating, setCreating, records } = catalog;
  const { finished } = useJobs();
  const latest=useAsync(async signal=>{
    const all=await api('/data/versions/embedding',{signal,query:{status:'done',limit:100}});
    const real=all.records.filter(record=>!record.providers?.includes('hash') && !/^hash(?:-|$)/i.test(record.model || ''));
    const local=real.find(record=>record.providers?.length && record.providers.every(provider=>provider==='sentence_transformers'));
    return {preferred:local || real[0],records:all.records,free:Boolean(local)};
  },[active,finished],{enabled:active});
  const [learningChoice,setLearningChoice]=useState('');
  const candidates=[latest.data?.preferred,...(latest.data?.records || [])].filter(Boolean).filter((record,i,rows)=>rows.findIndex(other=>other.kind===record.kind && other.record_id===record.record_id)===i);
  const latestRecord=candidates.find(record=>`${record.kind}:${record.record_id}`===learningChoice) || latest.data?.preferred;
  const providers=latestRecord?.providers?.length?latestRecord.providers:[latestRecord?.provider];
  const isLocal=Boolean(latestRecord && providers.length && providers.every(provider=>['hash','sentence_transformers'].includes(provider)));
  const [sharing, setSharing] = useState(false);
  useEffect(() => { if (active) catalog.list.reload(); }, [active, finished]);
  const openVersion = (record) => catalog.open({ version: record.record_id, kind: record.kind });
  const route = routeVersion(params, KINDS, "version");
  const name = (record) => record.filename || record.label || "—";

  return <section id="view-embedding" className="view-section">
    <header className="page-head">
      <div><ScreenTitle>{glossary("embed").plain}<small>{glossary("embed").term}</small></ScreenTitle><p>{glossary("embed").what}</p></div>
      <div className="actions">
        <details className="page-tools"><summary>색인 공유 도구</summary><div><Button aria-haspopup="dialog" onClick={() => { setCreating(null); setSharing(true); }}>공유 인덱스 만들기</Button></div></details>
        <a className="btn btn-primary" href="/rag-work">새 작업 시작하기</a><Button className="btn btn-quiet" aria-haspopup="dialog" onClick={() => setCreating({})}>고급: 이 단계만 따로 만들기<span className="sr-only"> · 검색용 변환·색인</span></Button>
      </div>
    </header>
    <DataNav current="embedding" />
    <FlowStrip stage="embedding" record={latestRecord}/>
    <StageIntro name="embed" />
    <div className="latest-embedding" aria-label="최신 결과 눈으로 보기">
      <h2>눈으로 보기 · 같은 뜻은 가까워요</h2>
      <Field label="눈으로 볼 결과"><Select value={latestRecord?`${latestRecord.kind}:${latestRecord.record_id}`:''} disabled={!candidates.length} onChange={event=>setLearningChoice(event.target.value)}><option value="" disabled>완료된 결과를 준비하고 있어요</option>{candidates.map(record=><option key={`${record.kind}:${record.record_id}`} value={`${record.kind}:${record.record_id}`}>{record.model || '연습용 모델'} · {fmtTime(record.created_at)} · 문서 {record.documents?.length || 1}개</option>)}</Select></Field>
      <p className="learning-model-note">{!latestRecord?'완료된 검색용 변환 결과가 있으면 여기서 살펴볼 수 있어요.':isLocal?'이 결과는 로컬 모델이라 비용 없이 단어와 뜻을 살펴봐요.':'OpenAI 결과예요. 새 단어 계산은 예상 비용을 확인한 뒤에만 실행해요.'}</p>
      <EmbeddingLearning key={latestRecord?`${latestRecord.kind}:${latestRecord.record_id}`:'pending'} record={latestRecord} sourceKind={latestRecord?.kind} recordId={latestRecord?.record_id}/>
    </div>
    <LabCatalogSection catalog={catalog} label="저장된 임베딩 버전" heading={`${glossary('embed').plain} 결과`} filterLabel="임베딩 버전 필터"
      placeholder="별칭, 문서명, 청킹 버전, 모델 또는 버전" loadingText="임베딩 버전을 불러오는 중이에요."
      emptyText="표시할 임베딩 버전이 없어요." pagerLabel="임베딩 버전 목록 페이지"
      filters={<CatalogFilter label="모델" value={catalog.filters.model}
        options={(catalog.list.data?.models || []).map((model) => ({ name: model, label: model }))}
        onChange={(value) => catalog.filter("model", value)} />}>
      <CatalogTable onRetry={setCreating} className="embedding-version-table" label="임베딩 버전 목록" columns={COLUMNS} records={records}
        rowKey={(record) => `${record.kind}-${record.record_id}`} onOpen={openVersion} name={name}
        row={(record, nameCell) => <>
          <td>{nameCell}</td>
          <td><div className="embedding-version-sources"><SourceLinks sources={record.sources} /></div></td>
          <td>{record.model || "—"}</td>
          <td className="num">{record.dimension?.toLocaleString("ko") ?? "—"}</td>
          <td className="num">{record.vector_count?.toLocaleString("ko") ?? "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td><code>{record.version}</code></td>
          <td><VersionProgress syncKind="embedding" record={record} label={`${name(record)} 임베딩 진행`} onRetry={setCreating} retryLabel="검색용 변환·색인 다시 실행" /></td>
        </>} />
    </LabCatalogSection>
    {active && creating && <EmbeddingConfigDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={catalog.queued} onOpenVersion={openVersion} />}
    {active && sharing && <SharedIndexDialog onClose={() => setSharing(false)} onQueued={catalog.queued} />}
    {active && !creating && !sharing && route && <EmbeddingResultDialog key={`${route.kind}-${route.id}`}
      recordId={route.id} kind={route.kind} onClose={() => setRouteParams({ version: null, kind: null })} />}
  </section>;
}

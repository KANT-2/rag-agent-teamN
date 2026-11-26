import { useSuggestedName } from "../../lib/suggest-name.js";
import { useSearchQuery } from '../../lib/search.js';
import { SearchInput, NoSearchResults } from '../../components/SearchInput.jsx';
import { useState } from "react";
import { MiniJourney, journeyPosition, JOURNEY_STOPS } from "../../components/MiniJourney.jsx";
import { SettledContent } from "../../components/SettledContent.jsx";
import { plain } from "../../lib/glossary.js";
import { Checkbox, Field, FieldSet, OptionList, OptionCard, TextInput } from "../../components/form.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { creatorLabel, workLabel } from "../../lib/format.js";
import { navigate, readRoute } from "../../lib/router.js";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { useWorkList } from "./work-hooks.js";
import { workHref, workJobText } from "./work-api.js";

/** 새 작업 만들기와 팀 작업 목록 */
export function WorkList({ catalog, active }) {
  const search = useSearchQuery({active});
  const [mine,setMine]=useState(false);
  const [practice,setPractice]=useState(false);
  const [custom,setCustom]=useState(false);
  const { data, error, loading, reload } = useWorkList(active, search.query);
  const [workName, setWorkName] = useSuggestedName([practice ? "연습" : "매뉴얼 전체"], (data || []).map(work => work.name));
  const documents = [...(catalog?.document_info || [])].sort((a,b) => (a.page_count ?? Infinity) - (b.page_count ?? Infinity) || a.bytes - b.bytes);
  const estimate = pages => pages == null ? '쪽수를 확인할 수 없어요' : `${pages}쪽 · 예상 ${Math.max(1, Math.ceil(pages / 60))}~${Math.max(2, Math.ceil(pages / 15))}분`;

  const [create, creating] = useAction(async (fields) => {
    if (custom && !fields.getAll("source_files").length) throw new Error("PDF를 한 개 이상 골라 주세요.");
    const sourceFiles = fields.getAll("source_files").length ? fields.getAll("source_files") : practice ? documents.slice(0,1).map(doc=>doc.filename) : documents.map(doc=>doc.filename);
    if (!sourceFiles.length) throw new Error("PDF를 한 개 이상 선택하세요.");
    const work = await api("/rag-work", { method: "POST", body: { source_files: sourceFiles, name: fields.get("name")?.trim() || workName } });
    // 기다리는 동안 다른 화면이나 작업으로 옮겼으면 그대로 둔다
    const route = readRoute();
    if (route.view === "rag-work" && !route.params.has("work")) navigate(workHref(work.work_id, "parse"));
  });
  return (
    <>
      <header className="page-head"><div><ScreenTitle id="work-title">{plain("workbench")}</ScreenTitle><p>매뉴얼 전체와 팀 기본 설정으로 바로 시작해요.</p></div>
        <Button id="work-quick-start" className="btn btn-primary" busy={creating.busy} disabled={!documents.length || creating.busy} onClick={()=>{const fields=new FormData();documents.forEach(doc=>fields.append('source_files',doc.filename));create(fields);}}>매뉴얼 전체로 바로 시작</Button>
      </header>
      <MiniJourney/>
      <Status id="work-status" error={creating.error} />
      <SettledContent identity="work-start" ready={Boolean(catalog && (data || error))} loadingLabel={!catalog?'문서 목록을 불러오고 있어요.':'작업을 불러오고 있어요.'}><div id="work-start" className="work-start">
        <section className="work-create" aria-labelledby="work-create-title">
          <h2 id="work-create-title">새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            create(new FormData(event.currentTarget));
          }}>
            <p className="work-create-scope"><strong>매뉴얼 {documents.length}개</strong> · 팀 기본 설정 <span className="faint">· 저장된 결과는 다시 써요</span></p>
            <Checkbox checked={practice} onChange={event=>setPractice(event.target.checked)}>연습 모드 · 작은 매뉴얼 1개로 약 2분</Checkbox>
            <details><summary>고급: 일부 문서만 고르기</summary>
              <Checkbox checked={custom} onChange={event=>setCustom(event.target.checked)}>사용할 문서를 직접 골라요</Checkbox>
              {custom && <FieldSet id="work-source" legend="사용할 PDF"><OptionList className="pdf-start-cards">{documents.map(doc=><OptionCard key={doc.filename} type="checkbox" name="source_files" value={doc.filename} defaultChecked title={doc.filename} summary={estimate(doc.page_count)}/>)}</OptionList></FieldSet>}
            </details>
            <Field label="작업 이름"><TextInput id="work-name" name="name" maxLength={120} value={workName} onChange={event => setWorkName(event.target.value)} placeholder="겹치지 않는 이름을 미리 채워 뒀어요" />
            </Field>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="work-browse" aria-label="작업 목록">
          <div className="work-browse-head">
            <h2>작업</h2>
            <div className="segmented" role="group" aria-label="보기">
              <button type="button" aria-pressed={!mine} onClick={()=>setMine(false)}>팀 작업</button>
              <button type="button" aria-pressed={mine} onClick={()=>setMine(true)}>내 작업</button>
            </div>
          </div>
          <Field label="작업 검색" htmlFor="work-search"><SearchInput id="work-search" search={search} placeholder="작업 이름, 문서, 작성자 닉네임" /></Field>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중이에요.
          </LoadState>
          <ul id="work-list" className="row-list">
            {data?.filter(work=>!mine || work.can_edit!==false).map((work) => {
              const position = journeyPosition(work), failed = work.job?.status === 'failed', finished = work.completed.includes('generation');
              const where = failed ? `${plain(JOURNEY_STOPS[position][0])}에서 멈춤` : finished ? '답까지 끝남' : position === 0 && !work.completed.length ? '시작 전' : `${plain(JOURNEY_STOPS[Math.max(0, position - 1)][0])}까지 끝남`;
              return <li key={work.work_id} className="saved-work-card">
                <a href={workHref(work.work_id)} className="work-list-link">
                  <span className="row-main"><strong>{workLabel(work.name)}</strong>
                    <span className="row-meta">{creatorLabel(work)}{work.updated_at ? ` · ${new Date(work.updated_at).toLocaleString("ko-KR",{timeZone:"Asia/Seoul",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})}` : ''} · {where}{work.job && isJobActive(work.job) ? ` · ${workJobText(work.job)}` : ''}</span></span>
                  <span className={`row-progress${failed ? ' failed' : ''}`} aria-label={`다섯 역 중 ${finished ? 5 : position}개 끝남`}>{JOURNEY_STOPS.map(([key], i) => <i key={key} data-on={finished || i < position ? '' : undefined} data-line={i < 3 ? 'prep' : 'question'} />)}</span>
                  <span className="row-action">{work.can_edit === false ? '보기' : '이어 하기'}</span>
                </a>
              </li>;
            })}
            {data?.length === 0 && !loading && !error && <li className="faint">{search.query ? <NoSearchResults search={search}/> : "아직 시작한 작업이 없어요."}</li>}
          </ul>
        </section>
      </div></SettledContent>
    </>
  );
}

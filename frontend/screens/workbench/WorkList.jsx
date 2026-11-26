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
  const documents = [...(catalog?.document_info || [])].sort((a,b) => (a.page_count ?? Infinity) - (b.page_count ?? Infinity) || a.bytes - b.bytes);
  const estimate = pages => pages == null ? '쪽수를 확인할 수 없어요' : `${pages}쪽 · 예상 ${Math.max(1, Math.ceil(pages / 60))}~${Math.max(2, Math.ceil(pages / 15))}분`;

  const [create, creating] = useAction(async (fields) => {
    if (custom && !fields.getAll("source_files").length) throw new Error("PDF를 한 개 이상 골라 주세요.");
    const sourceFiles = fields.getAll("source_files").length ? fields.getAll("source_files") : practice ? documents.slice(0,1).map(doc=>doc.filename) : documents.map(doc=>doc.filename);
    if (!sourceFiles.length) throw new Error("PDF를 한 개 이상 선택하세요.");
    const work = await api("/rag-work", { method: "POST", body: { source_files: sourceFiles, name: fields.get("name")?.trim() || `${practice ? "연습" : "매뉴얼 전체"} · ${new Date().toLocaleDateString("ko-KR",{timeZone:"Asia/Seoul"})}` } });
    // 기다리는 동안 다른 화면이나 작업으로 옮겼으면 그대로 둔다
    const route = readRoute();
    if (route.view === "rag-work" && !route.params.has("work")) navigate(workHref(work.work_id, "parse"));
  });
  return (
    <>
      <header className="page-head"><div><ScreenTitle id="work-title">{plain("workbench")}</ScreenTitle><p>매뉴얼 전체와 팀 기본 설정으로 시작해요. 같은 읽기 설정의 저장된 결과는 다시 써요.</p></div>
        <Button id="work-quick-start" className="btn btn-primary" busy={creating.busy} disabled={!documents.length || creating.busy} onClick={()=>{const fields=new FormData();documents.forEach(doc=>fields.append('source_files',doc.filename));create(fields);}}>매뉴얼 전체로 바로 시작</Button>
      </header>
      <MiniJourney/>
      <Status id="work-status" error={creating.error} />
      <SettledContent identity="work-start" ready={Boolean(catalog && (data || error))} loadingLabel={!catalog?'문서 목록이 준비되면 바로 시작할 수 있어요.':'팀 작업을 불러오고 있어요.'}><div id="work-start" className="two-col">
        <section className="journey-card work-create-card">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            create(new FormData(event.currentTarget));
          }}>
            <p>매뉴얼 {documents.length}개 · 팀 기본 설정으로 다섯 역을 지나가요.</p>
            <p className="note">저장된 문서 읽기 결과가 있으면 자동으로 다시 써요. 같은 문서 전체로 비교해야 공식 채점과도 맞춰 볼 수 있어요.</p>
            <Checkbox checked={practice} onChange={event=>setPractice(event.target.checked)}>연습 모드 (작은 매뉴얼 1개, 약 2분)</Checkbox>
            <details><summary>고급: 일부 문서만 고르기</summary>
              <Checkbox checked={custom} onChange={event=>setCustom(event.target.checked)}>사용할 문서를 직접 골라요</Checkbox>
              {custom && <FieldSet id="work-source" legend="사용할 PDF"><OptionList className="pdf-start-cards">{documents.map(doc=><OptionCard key={doc.filename} type="checkbox" name="source_files" value={doc.filename} defaultChecked title={doc.filename} summary={estimate(doc.page_count)}/>)}</OptionList></FieldSet>}
            </details>
            <Field label="작업 이름 (선택)"><TextInput id="work-name" name="name" maxLength={120} placeholder="비우면 매뉴얼 전체와 날짜로 붙여요" />
            </Field>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="journey-card" aria-label="팀 작업">
          <h2>팀 작업</h2>
          <div className="chip-filters"><Button aria-pressed={!mine} onClick={()=>setMine(false)}>팀 작업</Button><Button aria-pressed={mine} onClick={()=>setMine(true)}>내 작업</Button></div><Field label="작업 검색" htmlFor="work-search"><SearchInput id="work-search" search={search} placeholder="작업 이름, 문서, 작성자 닉네임" /></Field>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중이에요.
          </LoadState>
          <ul id="work-list" className="rows">
            {data?.filter(work=>!mine || work.can_edit!==false).map((work) => (
              <li key={work.work_id} className="saved-work-card">
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{workLabel(work.name)}</strong>
                  <span className="small faint">작업자 {creatorLabel(work)}</span>
                  
                  <span>{journeyPosition(work)+1}번째 역: {plain(JOURNEY_STOPS[journeyPosition(work)][0])}{work.can_edit===false?' 결과를 볼 수 있어요':work.job?.status==='failed'?'에서 멈췄어요':work.completed.includes('generation')?'까지 끝났어요':'부터 이어 갈 수 있어요'}</span>
                  <span className="btn btn-sm">{work.can_edit === false ? "이 설정으로 내 작업 만들기 →" : "이어 하기 →"}</span>
                  {work.job && <span className="small">{workJobText(work.job)}{isJobActive(work.job) &&
                    <span className="work-job-dots" aria-hidden="true" />}</span>}
                  
                </a>
              </li>
            ))}
            {data?.length === 0 && !loading && !error && <li className="faint">{search.query ? <NoSearchResults search={search}/> : "아직 시작한 작업이 없어요."}</li>}
          </ul>
        </section>
      </div></SettledContent>
    </>
  );
}

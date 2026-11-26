import { useState } from "react";
import { MiniJourney, journeyPosition, JOURNEY_STOPS } from "../../components/MiniJourney.jsx";
import { SettledContent } from "../../components/SettledContent.jsx";
import { plain } from "../../lib/glossary.js";
import { Field, FieldSet, OptionList, OptionCard, TextInput } from "../../components/form.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { creatorLabel } from "../../lib/format.js";
import { navigate, readRoute } from "../../lib/router.js";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { useWorkList } from "./work-hooks.js";
import { workHref, workJobText } from "./work-api.js";

/** 새 작업 만들기와 팀 작업 목록 */
export function WorkList({ catalog, active }) {
  const [search, setSearch] = useState("");
  const { data, error, loading, reload } = useWorkList(active, search);
  const documents = [...(catalog?.document_info || [])].sort((a,b) => (a.page_count ?? Infinity) - (b.page_count ?? Infinity) || a.bytes - b.bytes);
  const estimate = pages => pages == null ? '쪽수를 확인할 수 없어요' : `${pages}쪽 · 예상 ${Math.max(1, Math.ceil(pages / 60))}~${Math.max(2, Math.ceil(pages / 15))}분`;

  const [create, creating] = useAction(async (fields) => {
    const sourceFiles = fields.getAll("source_files");
    if (!sourceFiles.length) throw new Error("PDF를 한 개 이상 선택하세요.");
    const work = await api("/rag-work", { method: "POST", body: { source_files: sourceFiles, name: fields.get("name")?.trim() || `${sourceFiles[0].replace(/\.pdf$/i,'')}로 첫 연습` } });
    // 기다리는 동안 다른 화면이나 작업으로 옮겼으면 그대로 둔다
    const route = readRoute();
    if (route.view === "rag-work" && !route.params.has("work")) navigate(workHref(work.work_id, "parse"));
  });
  return (
    <>
      <header className="page-head"><div><ScreenTitle id="work-title">{plain("workbench")}</ScreenTitle><p>작은 매뉴얼로 약 2분, 다섯 역을 지나 답을 만드는 연습을 해요.</p></div>
        <Button id="work-quick-start" className="btn btn-primary" busy={creating.busy} disabled={!documents.length || creating.busy} onClick={()=>{const fields=new FormData();fields.append('source_files',documents[0].filename);create(fields);}}>작은 매뉴얼로 바로 시작</Button>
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
            <FieldSet id="work-source" legend="사용할 PDF">
              <p className="note">처음이면 작은 문서 하나로 시작하세요. 시간은 문서와 컴퓨터에 따라 달라져요.</p>
              <OptionList className="pdf-start-cards">{documents.map((doc,index)=><OptionCard key={doc.filename} type="checkbox" name="source_files" value={doc.filename} defaultChecked={index===0}
                title={doc.filename} summary={<span>{estimate(doc.page_count)}{index===0?' · 추천':''}</span>}/>)}</OptionList>
            </FieldSet>
            <Field label="작업 이름 (선택)"><TextInput id="work-name" name="name" maxLength={120} placeholder="비워도 돼요. 문서 이름으로 붙여요" />
            </Field>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="journey-card" aria-label="팀 작업">
          <h2>팀 작업</h2>
          <Field label="작업 검색"><TextInput id="work-search" type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="작업 이름, 문서, 작성자 닉네임" /></Field>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중이에요.
          </LoadState>
          <ul id="work-list" className="rows">
            {data?.map((work) => (
              <li key={work.work_id} className="saved-work-card">
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{work.name}</strong>
                  <span className="small faint">작업자 {creatorLabel(work)}</span>
                  <MiniJourney current={journeyPosition(work)}/>
                  <span>{journeyPosition(work)+1}번째 역: {plain(JOURNEY_STOPS[journeyPosition(work)][0])}{work.job?.status==='failed'?'에서 멈췄어요':work.completed.includes('generation')?'까지 끝났어요':'부터 이어 갈 수 있어요'}</span>
                  <span className="btn btn-sm">{work.can_edit === false ? "결과 보기 · 내 작업으로 가져오기 →" : "이어 하기 →"}</span>
                  {work.job && <span className="small">{workJobText(work.job)}{isJobActive(work.job) &&
                    <span className="work-job-dots" aria-hidden="true" />}</span>}
                  {work.comparison && <span className="small faint">A 기준 · {work.comparison.name}</span>}
                </a>
              </li>
            ))}
            {data?.length === 0 && !loading && !error && <li className="faint">아직 시작한 작업이 없어요.</li>}
          </ul>
        </section>
      </div></SettledContent>
    </>
  );
}

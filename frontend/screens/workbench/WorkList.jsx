import { Checkbox, Field, FieldSet, TextInput } from "../../components/form.jsx";
import { useState } from "react";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { creatorLabel } from "../../lib/format.js";
import { navigate, readRoute } from "../../lib/router.js";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { useWorkList } from "./work-hooks.js";
import { workHref, workJobText } from "./work-api.js";
import { LocalImportDialog } from "./LocalImportDialog.jsx";

/** 새 작업 만들기와 팀 작업 목록 */
export function WorkList({ catalog, active }) {
  const [search, setSearch] = useState("");
  const [importing, setImporting] = useState(false);
  const { data, error, loading, reload } = useWorkList(active, search);
  const documents = catalog?.documents || [];
  const [create, creating] = useAction(async (fields) => {
    const sourceFiles = fields.getAll("source_files");
    if (!sourceFiles.length) throw new Error("PDF를 한 개 이상 선택하세요.");
    const work = await api("/rag-work", { method: "POST", body: { source_files: sourceFiles, name: fields.get("name") } });
    // 기다리는 동안 다른 화면이나 작업으로 옮겼으면 그대로 둔다
    const route = readRoute();
    if (route.view === "rag-work" && !route.params.has("work")) navigate(workHref(work.work_id, "parse"));
  });
  return (
    <>
      <header className="page-head"><ScreenTitle id="work-title">단계별 RAG 작업</ScreenTitle>
        <Button onClick={() => setImporting(true)}>로컬 결과 등록</Button>
      </header>
      {importing && <LocalImportDialog close={() => { setImporting(false); reload(); }} />}
      <Status id="work-status" error={creating.error} />
      <div id="work-start" className="two-col">
        <section className="block">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            create(new FormData(event.currentTarget));
          }}>
            <FieldSet id="work-source" legend="사용할 PDF">
              {documents.map((name) => <Checkbox key={name} name="source_files" value={name} defaultChecked>
                 {name}
              </Checkbox>)}
            </FieldSet>
            <Field label="작업 이름"><TextInput id="work-name" name="name" maxLength={120} placeholder="비우면 PDF 이름을 사용" />
            </Field>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="block" aria-label="팀 작업">
          <h2>팀 작업</h2>
          <form className="actions" role="search" onSubmit={(event) => { event.preventDefault(); setSearch(new FormData(event.currentTarget).get("search").trim()); }}>
            <Field label="작성자·작업 검색"><TextInput name="search" type="search" placeholder="작성자 이름 또는 작업 이름" maxLength={240} /></Field>
            <Button type="submit">찾기</Button>
          </form>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중입니다.
          </LoadState>
          <ul id="work-list" className="rows">
            {data?.map((work) => (
              <li key={work.work_id}>
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{work.name}</strong>
                  <span className="small faint">작업자 {creatorLabel(work)}</span>
                  <span className="small faint">{work.source_files.join(", ")} · {work.completed.length}/{catalog?.workflow.length} 단계</span>
                  {work.job && <span className="small">{workJobText(work.job)}{isJobActive(work.job) &&
                    <span className="work-job-dots" aria-hidden="true" />}</span>}
                  {work.comparison && <span className="small faint">A 기준 · {work.comparison.name}</span>}
                </a>
              </li>
            ))}
            {data?.length === 0 && !loading && !error && <li className="faint">아직 시작한 작업이 없습니다.</li>}
          </ul>
        </section>
      </div>
    </>
  );
}

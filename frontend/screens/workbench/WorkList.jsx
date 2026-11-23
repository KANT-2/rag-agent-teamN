import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { navigate, parseHash } from "../../lib/router.js";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { useWorkList } from "./work-hooks.js";
import { workHref, workJobText } from "./work-api.js";

/** 새 작업 만들기와 내 작업 목록 */
export function WorkList({ catalog, active }) {
  const { data, error, loading, reload } = useWorkList(active);
  const documents = catalog?.documents || [];
  const [create, creating] = useAction(async (fields) => {
    const sourceFiles = fields.getAll("source_files");
    if (!sourceFiles.length) throw new Error("PDF를 한 개 이상 선택하세요.");
    const work = await api("/rag-work", { method: "POST", body: { source_files: sourceFiles, name: fields.get("name") } });
    // 기다리는 동안 다른 화면이나 작업으로 옮겼으면 그대로 둔다
    const route = parseHash();
    if (route.view === "rag-work" && !route.params.has("work")) navigate("rag-work", { work: work.work_id, stage: "parse" });
  });
  return (
    <>
      <header className="page-head"><ScreenTitle id="work-title">단계별 RAG 작업</ScreenTitle></header>
      <Status id="work-status" error={creating.error} />
      <div id="work-start" className="two-col">
        <section className="block">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            create(new FormData(event.currentTarget));
          }}>
            <fieldset id="work-source" className="form-stack">
              <legend>사용할 PDF</legend>
              {documents.map((name) => <label key={name} className="checkbox-label">
                <input name="source_files" type="checkbox" value={name} defaultChecked /> {name}
              </label>)}
            </fieldset>
            <label className="field">작업 이름
              <input id="work-name" name="name" maxLength={120} placeholder="비우면 PDF 이름을 사용" />
            </label>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="block" aria-label="내 작업">
          <h2>내 작업</h2>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중입니다.
          </LoadState>
          <ul id="work-list" className="rows">
            {data?.map((work) => (
              <li key={work.work_id}>
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{work.name}</strong>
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

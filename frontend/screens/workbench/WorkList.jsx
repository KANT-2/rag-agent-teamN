import { plain } from "../../lib/glossary.js";
import { Checkbox, Field, FieldSet, TextInput } from "../../components/form.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { creatorLabel } from "../../lib/format.js";
import { navigate, readRoute } from "../../lib/router.js";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { useWorkList } from "./work-hooks.js";
import { workHref, workJobText } from "./work-api.js";

/** 새 작업 만들기와 내 작업 목록 */
export function WorkList({ catalog, active }) {
  const { data, error, loading, reload } = useWorkList(active);
  const documents = [...(catalog?.document_info || [])].sort((a,b) => (a.page_count ?? Infinity) - (b.page_count ?? Infinity) || a.bytes - b.bytes);
  const estimate = pages => pages == null ? '쪽수를 확인할 수 없어요' : `${pages}쪽 · 예상 ${Math.max(1, Math.ceil(pages / 60))}~${Math.max(2, Math.ceil(pages / 15))}분`;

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
      <header className="page-head"><ScreenTitle id="work-title">{plain("workbench")}</ScreenTitle></header>
      <Status id="work-status" error={creating.error} />
      <div id="work-start" className="two-col">
        <section className="block">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            create(new FormData(event.currentTarget));
          }}>
            <FieldSet id="work-source" legend="사용할 PDF">
              <p className="note">처음이면 작은 문서 하나로 시작하세요. 시간은 문서와 컴퓨터에 따라 달라져요.</p>
              {documents.map((doc,index) => <Checkbox key={doc.filename} name="source_files" value={doc.filename} defaultChecked={index === 0}>
                 {doc.filename} <span className="small faint">{estimate(doc.page_count)}{index === 0 && ' · 처음 시작에 추천해요'}</span>
              </Checkbox>)}
            </FieldSet>
            <Field label="작업 이름"><TextInput id="work-name" name="name" maxLength={120} placeholder="예: 작은 매뉴얼로 첫 질문 해보기" />
            </Field>
            <div className="actions">
              <Button id="work-create-submit" className="btn btn-primary" type="submit" disabled={creating.busy || !documents.length}>작업 시작</Button>
            </div>
          </form>
        </section>
        <section className="block" aria-label="내 작업">
          <h2>내 작업</h2>
          <LoadState loading={loading && !data?.length} error={error} retry={reload}>
            작업을 불러오는 중이에요.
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
            {data?.length === 0 && !loading && !error && <li className="faint">아직 시작한 작업이 없어요.</li>}
          </ul>
        </section>
      </div>
    </>
  );
}

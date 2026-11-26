/** 단계별로 만들기 화면: 주소에 작업이 있으면 그 작업, 없으면 작업 목록. */
import { api } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { useScreenParams } from "../../lib/router.js";
import { LoadState } from "../../components/ui.jsx";
import { WorkDetail } from "./WorkDetail.jsx";
import { WorkList } from "./WorkList.jsx";

export function Workbench({ active }) {
  // 다른 화면에 가 있는 동안에도 이 화면의 마지막 주소 값을 써서 작업, 입력, 결과를 그대로 남겨 둔다
  const route = useScreenParams(active);
  const catalog = useAsync((signal) => api("/rag-work/catalog", { signal }), []);
  const workId = route.get("work");

  return (
    <section id="view-rag-work" className="view-section">
      {workId ? <WorkDetail key={workId} workId={workId} catalog={catalog.data} params={route} active={active} />
        : <WorkList catalog={catalog.data} active={active} />}
      <LoadState loading={catalog.loading && !catalog.data} error={catalog.error} retry={catalog.reload}>작업 설정을 불러오고 있어요.</LoadState>
    </section>
  );
}

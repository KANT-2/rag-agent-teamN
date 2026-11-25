import { useConfirm, useToast } from "./feedback.jsx";
import { Row } from "./ui.jsx";
import { api } from "../lib/api.js";
import { fmtCount, fmtShort, sizeLabel } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { CACHE_STAGE_LABELS } from "../lib/labels.js";

export function CacheBlock({ active }) {
  const confirm = useConfirm();
  const toast = useToast();
  const { data, error, reload } = useAsync((signal) => api("/cache", { signal }), [active], { enabled: active });
  const clear = async (stage, label, entries) => {
    const what = stage ? `'${label}' 캐시 ${fmtCount(entries)}개` : "모든 캐시";
    if (!await confirm({ title: "캐시 비우기", message: `${what}를 비울까요? 색인과 실행 기록, 저장한 결과는 그대로예요.`, ok: "비우기" })) return;
    try {
      const res = await api("/cache", { method: "DELETE", query: { stage } });
      toast(`${stage ? label : "전체"} 캐시 ${fmtCount(res.deleted)}개를 비웠어요.`);
      reload();
    } catch (err) {
      toast(`캐시를 비우지 못했어요: ${err.message}`, true);
    }
  };
  const summary = (c) => `${fmtCount(c.entries)}개, ${sizeLabel(c.bytes)}`
    + (c.hits ? `, 적중 ${fmtCount(c.hits)}회, 약 ${fmtShort(c.saved_ms)} 절약` : "")
    + `${c.saved_cost ? `, $${c.saved_cost.toFixed(4)} 절약` : ""}`;
  const total = data?.total;
  return (
    <section className="block cache-overview" aria-label="캐시">
      <div className="block-head">
        <h2>캐시</h2>
        {total?.entries > 0 && <button type="button" className="btn btn-quiet btn-sm" onClick={() => clear(null, "전체", 0)}>모두 비우기</button>}
      </div>
      <p className="small faint">
        {error ? `캐시 정보를 불러오지 못했어요: ${error.message}` : total ? (total.entries ? summary(total) : "쌓인 캐시가 없어요.") : ""}
      </p>
      <ul className="rows compact">
        {(data?.stages || []).filter((st) => st.entries).map((st) => {
          const label = CACHE_STAGE_LABELS[st.stage] || st.stage;
          return (
            <Row key={st.stage} title={label} tip={st.stage} meta={summary(st)}
                 aside={<button type="button" className="btn btn-quiet btn-sm" aria-label={`${label} 캐시 비우기`}
                                onClick={() => clear(st.stage, label, st.entries)}>비우기</button>} />
          );
        })}
      </ul>
    </section>
  );
}


/** 실험 고르기: 관련 있는 실험을 묶어 먼저 보여 주고, 실험이 많으면 이름·데이터셋으로 좁혀 고를 수 있게 한다. */
import { useId, useState } from "react";
import { fmtTime } from "../../lib/format.js";

const SEARCH_FROM = 12;

/**
 * 기준(base) 실험과의 관계로 묶는다: 이 실험에서 만든 실험 → 이 실험의 기준 실험 → 같은 평가셋 → 다른 평가셋.
 * base 가 없으면 dataset 으로만 묶는다.
 */
function groups(list, base, dataset) {
  const others = list.filter((item) => item.experiment_id !== base?.experiment_id);
  const taken = new Set();
  const pick = (label, test) => {
    const items = others.filter((item) => !taken.has(item.experiment_id) && test(item));
    items.forEach((item) => taken.add(item.experiment_id));
    return [label, items];
  };
  const target = dataset ?? base?.dataset_name;
  return [
    base && pick("이 실험을 기준으로 만든 실험", (item) => item.parent_experiment_id === base.experiment_id),
    base?.parent_experiment_id && pick("이 실험의 기준 실험", (item) => item.experiment_id === base.parent_experiment_id),
    target && pick(`같은 평가셋 (${target})`, (item) => item.dataset_name === target),
    pick(target ? "다른 평가셋" : "모든 실험", () => true),
  ].filter((group) => group && group[1].length);
}

export function ExperimentSelect({ id, label, value, onChange, list, base = null, dataset = null, emptyLabel = "없음",
  className = "inline-label", showDataset = true }) {
  const [query, setQuery] = useState("");
  const searchId = useId();
  const q = query.trim().toLocaleLowerCase();
  const matches = (item) => !q || item.experiment_id === value ||
    [item.name, item.dataset_name, item.owner, item.experiment_id].some((text) => text?.toLocaleLowerCase().includes(q));
  const grouped = groups(list.filter(matches), base, dataset);
  const count = grouped.reduce((n, [, items]) => n + items.length, 0);
  const option = (item) => <option key={item.experiment_id} value={item.experiment_id}>
    {item.name}{showDataset ? ` · ${item.dataset_name}` : ""} · {fmtTime(item.created_at)}</option>;
  return <div className={`exp-select ${className}`}>
    <label htmlFor={id}>{label}</label>
    <div className="exp-select-controls">
      {list.length >= SEARCH_FROM && <>
        <label htmlFor={searchId} className="sr-only">{label} 찾기</label>
        <input id={searchId} type="search" className="exp-select-search" placeholder="찾기" value={query}
          onChange={(e) => setQuery(e.target.value)} />
      </>}
      <select id={id} value={value || ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyLabel}</option>
        {grouped.map(([group, items]) => <optgroup key={group} label={group}>{items.map(option)}</optgroup>)}
      </select>
    </div>
    {q && <span className="field-note">{count ? `${count}개 일치` : "일치하는 실험이 없습니다"}</span>}
  </div>;
}

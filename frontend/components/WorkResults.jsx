import { useState } from "react";
import { useReplayContent, useQueryPage } from "../lib/hooks.js";
import { fieldLabel, stageLabel } from "../lib/labels.js";
import { fmtTime } from "../lib/format.js";
import { Field, Select } from "./form.jsx";
import { Empty, LoadState, Panel, SectionHeading, Tag } from "./ui.jsx";
import { Pager } from "./Pager.jsx";
import { StructuredData } from "./ResultData.jsx";

export function WorkResults({ id }) {
  const runs = useReplayContent(id, "work_runs");
  const [index, setIndex] = useState(0), [collection, setCollection] = useState("");
  const [offset, setOffset] = useQueryPage(JSON.stringify([index, collection]));
  const [opened, setOpened] = useState(null);
  const page = useReplayContent(id, "work_items", { run_index: index, collection, offset, limit: 20 },
    { enabled: Boolean(runs.data?.items.length) });
  const data = page.data;
  return <Panel><SectionHeading title="저장된 단계별 결과">{runs.data && <Tag>{runs.data.total}개 실행</Tag>}</SectionHeading>
    <LoadState {...runs} retry={runs.reload}>단계 실행 목록을 읽는 중입니다.</LoadState>
    {runs.data?.total === 0 && <Empty>저장된 실행이 없습니다.</Empty>}
    {runs.data?.total > 0 && <Field label="단계 실행"><Select value={index} onChange={e => {
      setIndex(Number(e.target.value)); setCollection(""); setOpened(null);
    }}>{runs.data.items.map(r => <option key={r.index} value={r.index}>{r.index + 1}. {stageLabel(r.stage)}{r.started_at && " · " + fmtTime(r.started_at)}</option>)}</Select></Field>}
    <LoadState {...page} retry={page.reload}>선택한 실행의 결과를 읽는 중입니다.</LoadState>
    {data && <><details className="data-group"><summary>실행 요약</summary><StructuredData data={data.summary}/></details>
      {Object.keys(data.properties).length > 0 && <StructuredData data={data.properties}/>}
      {Object.keys(data.collections).length > 0 && <><Field label="결과 종류"><Select value={data.collection} onChange={e => {setCollection(e.target.value); setOpened(null);}}>
        {Object.entries(data.collections).map(([key, n]) => <option key={key} value={key}>{fieldLabel(key)} · {n.toLocaleString("ko")}개</option>)}
      </Select></Field>
      <Pager offset={offset} total={data.total} onChange={setOffset}/>
      {data.items.map((row, i) => {
        const position = offset + i;
        return <details key={position} className="data-group" open={opened === position}
          onToggle={e => {if (e.currentTarget.open) setOpened(position); else setOpened(v => v === position ? null : v);}}>
          <summary>{position + 1}. {row?.section_title || row?.chunk_id || row?.question || row?.source_file || fieldLabel(data.collection)}</summary>
          {opened === position && <StructuredData data={row}/>}
        </details>;
      })}
      {!data.items.length && <Empty>이 결과 종류에 저장된 항목이 없습니다.</Empty>}</>}
    </>}
  </Panel>;
}

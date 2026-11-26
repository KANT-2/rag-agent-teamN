import { useState } from "react";
import { Field, Select } from "./form.jsx";
import { api } from "../lib/api.js";
import { useAsync } from "../lib/hooks.js";
import { workLabel } from "../lib/format.js";
import { McpConnections } from "../screens/workbench/McpConnections.jsx";

/** 설정 > 다른 도구와 연결: 내 작업을 골라 MCP 연결(결과 고정, URL, 코드)을 관리한다. */
export function ToolConnections({ active }) {
  const works = useAsync(signal => api("/rag-work", { signal }), [], { enabled: active });
  const mine = (works.data || []).filter(work => work.can_edit !== false);
  const [chosen, setChosen] = useState("");
  const work = mine.find(item => item.work_id === chosen) || mine[0];
  return <section className="block" aria-labelledby="settings-tools">
    <h2 id="settings-tools">다른 도구와 연결</h2>
    <p className="small faint">내 작업의 설정과 결과를 다른 도구(MCP)에서 읽을 수 있게 연결해요.</p>
    {works.data && !mine.length && <p className="note">연결할 내 작업이 아직 없어요. 단계별로 만들기에서 작업을 시작해 주세요.</p>}
    {mine.length > 0 && <>
      <Field label="연결할 작업"><Select id="tools-work" value={work?.work_id || ""} onChange={event => setChosen(event.target.value)}>
        {mine.map(item => <option key={item.work_id} value={item.work_id}>{workLabel(item.name)}</option>)}</Select></Field>
      {work && <McpConnections key={work.work_id} work={work} />}
    </>}
  </section>;
}

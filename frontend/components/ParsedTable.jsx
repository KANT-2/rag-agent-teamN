import { Table } from "./ui.jsx";

function rowCells(row) {
  if (Array.isArray(row.cells)) return row.cells.map((value,i)=>[`열 ${i+1}`,String(value??"")]);
  const text = String(row.text || "");
  if (text.includes("|") && !/^.{1,60}?:\s/.test(text))
    return text.replace(/^\s*\||\|\s*$/g,"").split("|").map((value,i)=>[`열 ${i+1}`,value.trim()]);
  const cells = [];
  for (const line of text.split("\n")) {
    const match = /^([^:\n]{1,90}):\s+(.*)$/.exec(line);
    if (match) cells.push([match[1],match[2]]);
    else if (cells.length) cells.at(-1)[1] += "\n"+line;
    else cells.push(["열 1",line]);
  }
  return cells;
}

export function ParsedTable({ rows }) {
  const values = rows.map(row=>{
    const cells = Object.create(null), seen = new Map();
    for (const [label,text] of rowCells(row)) {
      const occurrence = (seen.get(label) || 0) + 1;
      seen.set(label, occurrence);
      cells[occurrence===1 ? label : `${label} (${occurrence})`] = text;
    }
    return cells;
  });
  const keys = [...new Set(values.flatMap(Object.keys))];
  const numbered = keys.every(k=>/^열 \d+$/.test(k));
  if (numbered) keys.sort((a,b)=>Number(a.slice(2))-Number(b.slice(2)));
  // Older parses kept column labels as the first numbered row. Only promote
  // recognizable labels, so the first data row survives ambiguous headers.
  const heading = numbered && values.length > 1 && keys.every(key=>/^(레벨\s*\d+|설명|옵션|항목|기능|설정|모델|용지 크기|용지 유형)$/.test(values[0][key]));
  const conditions = rows.some(r=>r.conditions?.length);
  return <section className="parsed-table-group"><span className="block-type">표 · {rows.length}행</span>
    <Table className="parsed-grid" scrollClassName="parsed-table-scroll"><thead><tr>
      {keys.map(key=><th scope="col" key={key} className={/설명|내용/.test(heading?values[0][key]:key) ? "description-column" : undefined}>{heading?values[0][key]:key}</th>)}{conditions && <th scope="col">적용 조건</th>}
    </tr></thead><tbody>{values.map((row,i)=>heading && !i ? null : <tr key={i}>
      {keys.map((key,j)=>j===0?<th scope="row" key={key}>{row[key]}</th>:<td key={key}>{row[key]}</td>)}
      {conditions && <td>{rows[i].conditions?.join(" · ")}</td>}</tr>)}</tbody></Table>
  </section>;
}

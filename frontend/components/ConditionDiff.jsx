/** Keep shared words and punctuation together, including spaces in regular expressions. */
function splitChanges(previous, current, pattern) {
  let start = 0, end = 0;
  const shorter = Math.min(previous.length, current.length);
  while (start < shorter && previous[start] === current[start]) start++;
  while (end < shorter - start && previous.at(-end-1) === current.at(-end-1)) end++;
  const units = pattern ? /[^|]+\|?|\|/g : /\s*[^\s]+|\s+/g;
  const tokens = text => text.slice(start,text.length-end).match(units) || [];
  const a = tokens(previous), b = tokens(current);
  const parts = [];
  function add(kind, text) {
    if (!text) return;
    if (parts.at(-1)?.kind === kind) parts.at(-1).text += text;
    else parts.push({kind, text});
  }
  add("same",previous.slice(0,start));
  // Bound work for large replacements. Matching outer context is already stripped.
  if (a.length * b.length <= 250000) {
    const lengths = Array.from({length:a.length+1},()=>new Uint32Array(b.length+1));
    for (let i=a.length-1; i>=0; i--) for (let j=b.length-1; j>=0; j--)
      lengths[i][j] = a[i] === b[j] ? 1+lengths[i+1][j+1] : Math.max(lengths[i+1][j],lengths[i][j+1]);
    let i=0, j=0;
    while (i<a.length || j<b.length) {
      if (i<a.length && j<b.length && a[i]===b[j]) {add("same",a[i++]); j++;}
      else if (i<a.length && (j===b.length || lengths[i+1][j]>=lengths[i][j+1])) add("removed",a[i++]);
      else add("added",b[j++]);
    }
  } else {add("removed",a.join("")); add("added",b.join(""));}
  add("same",previous.slice(previous.length-end));
  return parts;
}

function ChangedExcerpt({ parts, kind }) {
  const Element = kind === "added" ? "ins" : "del";
  const changes = parts.filter(part => part.kind === kind);
  if (!changes.length) return null;
  const limit = 180;
  let length = 0;
  const excerpt = changes.map(({text},i)=>{
    const remaining = limit-length;
    length += text.length;
    return remaining>0 && <Element key={i}>{text.slice(0,remaining)}</Element>;
  });
  return <div><strong>{kind==="added"?"추가":"삭제"}</strong> {excerpt}
    {length>limit && <details><summary>변경 구절 전체 {length.toLocaleString("ko")}자</summary>
      {changes.map(({text},i)=><Element key={i}>{text}</Element>)}</details>}
  </div>;
}

export function ConditionDiff({ before, after, pattern }) {
  const parts = splitChanges(before,after,pattern);
  function full(kind) {
    const Element = kind==="added" ? "ins" : "del";
    return parts.map(({kind:type,text},i)=>type==="same"?text:type===kind?<Element key={i}>{text}</Element>:null);
  }
  return <div className="condition-diff">
    <ChangedExcerpt parts={parts} kind="removed"/><ChangedExcerpt parts={parts} kind="added"/>
    <details><summary>공통 문구 포함 원문</summary><h4>기준 실험</h4><p>{full("removed")}</p>
      <h4>비교 실험</h4><p>{full("added")}</p></details>
  </div>;
}

import { useId } from "react";
import { ConditionDiff } from "./ConditionDiff.jsx";
import { CopyText } from "./CopyText.jsx";
import { Panel, SectionHeading } from "./ui.jsx";

const variables = {context:"선택된 근거 본문과 인용 라벨", question:"처리할 질문 본문", models:"질문에서 식별한 대상 모델명"};
function Template({text}) {
  return <pre className="prompt-template">{text.split(/((?<!\{)\{[A-Za-z_]\w*\}(?!\}))/g).map((part,i)=>
    /^\{\w+\}$/.test(part) ? <span className="template-variable" key={i} tabIndex={0}
      data-tip={variables[part.slice(1,-1)] || "실행할 때 채우는 템플릿 변수"}>{part}</span> : part)}</pre>;
}

function InstructionText({text}) {
  const blocks=[];
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) { blocks.push({type:"break"}); continue; }
    const match=line.match(/^\s*(\d+)[.)]\s+(.+)$/), last=blocks.at(-1);
    if (match) {
      const item={number:Number(match[1]),text:match[2]};
      if (last?.type==="list") last.items.push(item);
      else blocks.push({type:"list",items:[item]});
    } else if (last?.type==="list" && /^\s/.test(line)) last.items.at(-1).text+="\n"+line;
    else if (last?.type==="paragraph") last.text+="\n"+line;
    else blocks.push({type:"paragraph",text:line});
  }
  return <div className="prompt-instructions">{blocks.map((b,i)=>b.type==="list"?
    <ol key={i} start={b.items[0].number}>{b.items.map((item,j)=><li key={j} value={item.number}>{item.text}</li>)}</ol>:
    b.type==="paragraph"?<p key={i}>{b.text}</p>:null)}</div>;
}

const sections=[["system","시스템 프롬프트"],["user_template","사용자 템플릿"]];
export function PromptDocuments({prompt, previous, id, traceHref, recordedSystem, baselineSystem, compared=false}) {
  const tip=useId();
  const content=(config,system,key)=>config?.params?.[key] ?? (key==="system" ? system : undefined);
  const keys=sections.filter(([key])=>typeof content(prompt,recordedSystem,key)==="string" || typeof content(previous,baselineSystem,key)==="string");
  if (!prompt && !previous) return null;
  return <Panel id={id} className="prompt-documents"><SectionHeading title="프롬프트 전문">
    {traceHref && <a className="text-action" href={traceHref}>실제 메시지 보기 →</a>}</SectionHeading>
    {!keys.length && <p className="muted">이 기록에는 프롬프트 본문이 저장되어 있지 않습니다.</p>}
    {keys.map(([key,label])=>{
      const text=content(prompt,recordedSystem,key), old=content(previous,baselineSystem,key), present=typeof text==="string";
      const length=present ? Array.from(text).length : 0;
      return <article key={key} data-prompt={key}><header className="prompt-heading"><h3>{label}{key==="system" && recordedSystem!=null && <small> · 첫 실행 기록</small>}</h3>
        {present && <div><span tabIndex={0} data-tip="UTF-8 바이트 수를 4로 나눈 추정치입니다. 모델의 실제 토큰 수와 다를 수 있습니다.">
          {length.toLocaleString("ko")}자 · 약 {Math.ceil(new TextEncoder().encode(text).length/4).toLocaleString("ko")}토큰</span>
          <CopyText text={text} label="복사"/></div>}</header>
        {present ? (key==="system"?<InstructionText text={text}/>:<Template text={text}/>) : <p>현재 설정에서 삭제됨</p>}
        {compared && old!==text && <section className="prompt-changes" aria-labelledby={tip+key}>
          <h4 id={tip+key}>변경 구절</h4>{previous && old==null ?
            <p className="muted">기준 설정에는 이 본문이 기록되어 있지 않습니다.</p> :
            <ConditionDiff before={old ?? ""} after={text ?? ""}/>}</section>}
      </article>;
    })}
  </Panel>;
}

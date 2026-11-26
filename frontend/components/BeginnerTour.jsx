import { useEffect, useState } from 'react';
import { href, navigate } from '../lib/router.js';
import { LINES } from '../lib/glossary.js';
const STEPS = [
 { title:'노선도 읽는 법', text:`${LINES.prep}은 문서를 준비하고, ${LINES.question}은 근거를 찾아 답을 써요. 역 하나가 작업 한 단계예요.`, action:'노선도 보기', view:'home' },
 { title:'질문해 보기', text:'문서가 준비됐으면 홈의 질문 칸에 궁금한 내용을 적어 보세요. 답 아래의 근거 쪽수를 열어 확인해요.', action:'질문 칸으로 가기', view:'home' },
 { title:'첫 비교 만들기', text:`${LINES.compare}에서는 설정 하나를 바꿔 같은 질문으로 채점해요. 400자와 900자로 나눈 조각을 비교해 보세요.`, action:'첫 비교 만들기', view:'experiments' },
];
export function BeginnerTour({ active }) {
  const [open,setOpen] = useState(() => { try { return !localStorage.getItem('rag-tour-done'); } catch { return true; } });
  const [step,setStep] = useState(0);
  useEffect(() => { const show=() => { setStep(0); setOpen(true); }; window.addEventListener('rag-tour',show); return () => window.removeEventListener('rag-tour',show); }, []);
  function close() { setOpen(false); try { localStorage.setItem('rag-tour-done','1'); } catch { /* Closing works without storage. */ } }
  useEffect(() => {
    if (!open || !active) return;
    const target=document.querySelector(step===0?'.transit-card':step===1?'.home-question-form':'.comparison-card');
    target?.classList.add('tour-target');
    return ()=>target?.classList.remove('tour-target');
  },[open,active,step]);
  function next(value) {
    setStep(value);
    if (matchMedia('(max-width:600px)').matches) requestAnimationFrame(()=>document.querySelector(value===0?'.transit-card':value===1?'.home-question-form':'.comparison-card')?.scrollIntoView({block:'start'}));
  }
  if (!open || !active) return null;
  const item=STEPS[step];
  return <aside className="beginner-tour" aria-label="처음 둘러보기">
    <div className="block-head"><h2>{step+1}/3 · {item.title}</h2><button className="btn btn-sm" onClick={close}>둘러보기 닫기</button></div>
    <p>{item.text}</p><div className="actions">
      <button className="btn" onClick={() => { navigate(href(item.view,step === 2 ? {new:'chunks'} : {})); if (step === 1) document.getElementById('home-question')?.focus(); close(); }}>{item.action}</button>
      {step > 0 && <button className="btn" onClick={() => next(step-1)}>이전 안내</button>}
      {step < 2 ? <button className="btn btn-primary" onClick={() => next(step+1)}>다음 안내</button> : <button className="btn btn-primary" onClick={close}>둘러보기 마치기</button>}
    </div>
  </aside>;
}

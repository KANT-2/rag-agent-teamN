import { Button } from '../../components/ui.jsx';
import { STARTERS } from '../../lib/experiment-starters.js';
const LEARN={search:'단어가 달라도 뜻으로 찾을 수 있는지, 정확한 단어도 함께 찾으면 무엇이 달라지는지 알아봐요.'};
export function ExperimentWelcome({ create }) {
  return <section className="experiment-welcome line-compare" aria-label="첫 비교 안내">
    <svg viewBox="0 0 480 100" role="img" aria-label="같은 질문이 설정 A와 B를 지나 비교 결과에서 만나요"><path d="M25 50H100Q120 50 140 25H340Q360 50 380 50H455M100 50Q120 50 140 75H340Q360 50 380 50" fill="none" stroke="var(--line-compare)" strokeWidth="7" strokeLinecap="round"/>{[[25,50,'같은 질문'],[230,25,'설정 A'],[230,75,'설정 B'],[455,50,'결과']].map(([x,y,label])=><g key={label}><circle cx={x} cy={y} r="9" fill="var(--surface)" stroke="var(--station-ink)" strokeWidth="3"/><text x={x} y={y+22} textAnchor="middle" fill="var(--ink)" fontSize="12">{label}</text></g>)}</svg>
    <h2>한 가지만 바꿔 보고, 같은 질문으로 비교해요</h2>
    <p>두 설정에 같은 질문을 보내 어느 쪽이 정답 쪽을 더 잘 찾는지 봐요. 비교를 만들면 결과와 배운 점이 여기에 쌓여요.</p>
    <div className="starter-cards">{Object.entries(STARTERS).map(([key,item])=><article key={key} className="journey-card"><span className="station-symbol" aria-hidden="true"/><h3>{item.label}</h3><p><strong>알게 되는 것</strong> · {key==='chunks'?'작은 조각이 잘 찾는지, 큰 조각이 앞뒤 내용을 더 잘 담는지 알아봐요.':LEARN[key]}</p><p className="small faint">예상 1~3분 · 연습용 변환·답변 모델은 $0<br/>외부 모델을 고르면 실행 전에 비용을 확인해요.</p><Button className="btn btn-primary" aria-label={`${item.label} 이 비교 만들기`} onClick={()=>create(key)}>이 비교 만들기 →</Button></article>)}</div>
  </section>;
}

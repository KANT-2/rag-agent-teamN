import { glossary, LINES } from "../lib/glossary.js";
import { href } from "../lib/router.js";

const STOPS = [
  { key: "pdf", name: "문서 읽기", term: "PDF 분석", x: 90, y: 90, labelY: 44, line: "prep" },
  { key: "chunking", name: "조각 나누기", term: "청킹", x: 260, y: 90, labelY: 44, line: "prep", branch: true },
  { key: "embedding", name: "검색용 변환", term: "임베딩", x: 400, y: 90, labelY: 44, line: "prep" },
  { key: "question", name: "질문", term: "출발", x: 90, y: 260, labelY: 300, line: "question" },
  { key: "retrieval", name: "찾아보기", term: "검색, 환승역", x: 520, y: 260, labelY: 312, line: "question", transfer: true },
  { key: "generation", name: "답 쓰기", term: "생성", x: 760, y: 260, labelY: 300, line: "question" },
  { key: "validation", name: "근거 확인", term: "인용 검증", x: 960, y: 260, labelY: 300, line: "question" },
  { key: "arrival", name: "답변 도착", term: "실행 기록", x: 1110, y: 260, labelY: 312, line: "question", transfer: true },
].map(stop => ({ ...stop, name: glossary(stop.key).plain, term: glossary(stop.key).term }));
const stopHref = (key) => key === "question" ? "#home-question" : href(
  ["generation"].includes(key) ? "rag-work" : ["validation", "arrival"].includes(key) ? "traces" : key);

export function TransitMap({ failures = {}, answers = 0, submissionAnswers = 0, experiments = 0, best, todayCounts = {}, recentCounts = {} }) {
  const todayTotal=(todayCounts.manual || 0)+(todayCounts.submission || 0);
  const period=todayTotal ? "오늘" : "최근 7일", counts=todayTotal ? todayCounts : recentCounts;
  const today=(counts.manual || 0)+(counts.submission || 0);
  const arrivalLabel=`${period} 도착한 답 ${today}개 (공식 제출 ${counts.submission || 0} · 직접 ${counts.manual || 0})`;
  const comparison = experiments ? (best ? `최고 Hit@5 ${(best.hit_at_5 * 100).toFixed(1)}%` : "비교 결과를 기다려요") : "개통 전";
  const status = (stop) => failures[stop.key] ? `오늘 멈춘 작업 ${failures[stop.key]}건` : "운행 가능";
  const aria = (stop) => `${stop.name}, ${stop.term}, ${status(stop)}${stop.key === "arrival" ? `, 답변 ${answers}건` : ""}`;
  const mobileStops = [...STOPS.slice(0, 3), STOPS[4], ...STOPS.slice(5)];
  return <section className="transit-card" aria-label="노선도">
    <ul className="transit-legend" aria-label="노선 안내">
      <li><span className="line-sample prep" aria-hidden="true" /><strong>{LINES.prep}</strong><span>문서를 찾을 수 있게 만드는 길</span></li>
      <li><span className="line-sample question" aria-hidden="true" /><strong>{LINES.question}</strong><span>질문이 답이 되는 길</span></li>
      <li><span className={`line-sample compare ${experiments ? "open" : ""}`} aria-hidden="true" /><strong>{LINES.compare}</strong><span>{comparison}</span></li>
    </ul>
    <svg className="horizontal-map" viewBox="0 0 1200 430" width="100%" role="group" aria-label="준비 노선과 질문 노선은 찾아보기역에서 만나요">
      <path d="M260 90 V340 a40 40 0 0 0 40 40 H760" fill="none" stroke="var(--line-compare)" strokeWidth="10" strokeLinecap="round" strokeDasharray={experiments ? undefined : "18 14"} />
      <path d="M90 90 H440 a80 80 0 0 1 80 80 V260" fill="none" stroke="var(--line-prep)" strokeWidth="12" strokeLinecap="round" />
      <path d="M90 260 H1110" stroke="var(--surface)" strokeWidth="24" />
      <path d="M90 260 H1110" stroke="var(--line-question)" strokeWidth="12" strokeLinecap="round" />
      {STOPS.map((stop) => <a className="transit-station" key={stop.key} href={stopHref(stop.key)} aria-label={aria(stop)}>
        <rect className="station-target" x={stop.x - 42} y={stop.y - 42} width="84" height="84" rx="12" fill="transparent" />
        <circle className="station-ring" cx={stop.x} cy={stop.y} r={stop.transfer ? 24 : stop.branch ? 17 : 13}
          fill={stop.key === "arrival" ? "var(--line-question)" : "var(--surface)"} stroke="var(--station-ink)" strokeWidth={stop.transfer ? 6 : 5} />
        {stop.branch && <circle cx={stop.x} cy={stop.y} r="5" fill="var(--station-ink)" />}
        {stop.key === "arrival" && <circle cx={stop.x} cy={stop.y} r="8" fill="white" />}
        {stop.key === "retrieval" && <path d="M509 260h22M524 253l7 7-7 7" fill="none" stroke="var(--station-ink)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />}
        <text x={stop.x} y={stop.labelY} textAnchor="middle" className={`station-name ${stop.transfer ? "transfer" : ""}`}>{stop.name}</text>
        <text x={stop.x} y={stop.labelY + 20} textAnchor="middle" className="station-term">{stop.term}</text>
        {failures[stop.key] > 0 && <g><rect x={stop.x + 16} y={stop.y + 14} width="54" height="26" rx="13" fill="var(--line-stop)" />
          <text x={stop.x + 43} y={stop.y + 32} textAnchor="middle" fill="white" fontSize="13" fontWeight="700">멈춤</text></g>}
        {stop.key === "arrival" && <><text x="1110" y="125" textAnchor="middle" className="station-term arrival-period">{period} 도착한 답</text><text x="1110" y="200" textAnchor="middle" className="arrival-count transit-number">{today.toLocaleString("ko")}</text>
          <text x="1110" y="222" textAnchor="middle" className="station-term">{`공식 제출 ${counts.submission || 0} · 직접 ${counts.manual || 0}`}</text></>}
      </a>)}
      <a className="transit-station" href={href("experiments")} aria-label={`비교 결과, ${comparison}${failures.experiments ? ", 오늘 멈춘 작업 있음" : ""}`}>
        <rect className="station-target" x="718" y="338" width="370" height="84" rx="12" fill="transparent" />
        <circle className="station-ring" cx="760" cy="380" r="15" fill="var(--surface)" stroke="var(--line-compare)" strokeWidth="5" strokeDasharray={experiments ? undefined : "6 5"} />
        <text x="800" y="376" className="station-name">비교 결과</text>
        <text x="800" y="398" className="station-term">{experiments ? comparison : "개통 전, 눌러서 첫 비교 만들기"}</text>
        {failures.experiments > 0 && <g><rect x="784" y="336" width="54" height="26" rx="13" fill="var(--line-stop)" />
          <text x="811" y="354" textAnchor="middle" fill="white" fontSize="13" fontWeight="700">멈춤</text></g>}
      </a>
      <circle className="transit-train" cx="90" cy="260" r="10" fill="var(--line-question)" stroke="var(--surface)" strokeWidth="4" pointerEvents="none" aria-hidden="true" />
    </svg>
    <ol className="vertical-map" aria-label="세로 노선도">
      {mobileStops.map((stop) => <li key={stop.key} className={`${stop.line} ${stop.transfer ? "transfer" : ""}`}>
        <a href={stopHref(stop.key)} aria-label={aria(stop)}><strong>{stop.name}{failures[stop.key] > 0 && <span className="stop-badge">멈춤</span>}</strong>
          <span>{stop.key === "arrival" ? arrivalLabel : stop.term}</span></a>
      </li>)}
      <li className={`compare ${experiments ? "open" : ""}`}><a href={href("experiments")}><strong>비교 결과{failures.experiments > 0 && <span className="stop-badge">멈춤</span>}</strong><span>{comparison}</span></a></li>
    </ol>
  </section>;
}

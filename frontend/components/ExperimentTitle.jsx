/** Keep experiment conditions together when a long title wraps. */
export function ExperimentTitle({title}) {
 return <span className="result-title-parts">{String(title).split(/\s+·\s+/).map((part,i)=><span key={i}>{part}</span>)}</span>;
}

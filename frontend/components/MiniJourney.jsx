import { plain } from '../lib/glossary.js';
export const JOURNEY_STOPS=[['parse','문서'],['chunking','조각'],['embed','변환'],['dense','찾기'],['generation','답']];
export function journeyPosition(work) {
  const stage=work.job?.stage;
  if(stage==='parse')return 0;
  if(stage==='chunking')return 1;
  if(stage==='embed')return 2;
  if(stage==='generation' || work.completed?.includes('generation'))return 4;
  return work.completed?.includes('embed')?3:work.completed?.includes('chunking')?2:work.completed?.includes('parse')?1:0;
}
export function MiniJourney({current=-1}) {
  return <ol className="mini-journey" aria-label="다섯 역 안내">{JOURNEY_STOPS.map(([key],i)=><li key={key} aria-current={i===current?'step':undefined}><span className="station-symbol" aria-hidden="true"/><span>{i===3?'찾아보기':plain(key)}</span></li>)}</ol>;
}

import { useInitialReveal } from '../lib/initial-reveal.js';

export function SettledContent({ identity, ready, children, loadingLabel = '실험 내용을 불러오고 있어요.' }) {
  const visible=useInitialReveal(identity,ready);
  return <div className="experiment-load-boundary" aria-busy={!visible}>
    <div className="experiment-live" style={{visibility:visible ? 'visible' : 'hidden'}} aria-hidden={!visible} inert={!visible}>
      {children}
    </div>
    {!visible && <div className="experiment-loading-cover" role="status"><span>{loadingLabel}</span></div>}
  </div>;
}

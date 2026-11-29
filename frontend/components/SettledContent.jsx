import { Loading } from "./ui.jsx";
import { useInitialReveal } from '../lib/initial-reveal.js';

export function SettledContent({ identity, ready, children }) {
  const visible = useInitialReveal(identity, ready);
  return <div className="experiment-load-boundary" aria-busy={!visible}>
    <div className="experiment-live" aria-hidden={!visible} inert={!visible}>
      {children}
    </div>
    {!visible && <Loading className="experiment-loading-cover">실험 내용을 불러오고 있어요.</Loading>}
  </div>;
}

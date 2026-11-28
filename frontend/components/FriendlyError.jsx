import { CopyText } from './CopyText.jsx';
import { friendlyError } from '../lib/friendly-error.js';
import { href } from '../lib/router.js';
export function FriendlyError({ error, actions, children }) {
  if (children) return <div className="error-box" role="alert">{children}</div>;
  const detail = error?.message || String(error || '');
  if (!detail) return null;
  const help = friendlyError(error);
  return <div className="error-box" role="alert">
    <p>{help.reason}</p>
    <div className="actions">
      <a className="btn btn-sm" href={href(help.view)}>{help.action}</a>
      <CopyText text={detail} label="오류 원문 복사"/>
      {actions}
    </div>
  </div>;
}

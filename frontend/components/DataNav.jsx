import { glossary, plain } from '../lib/glossary.js';
import { href } from '../lib/router.js';

export const DATA_VIEWS = ['pdf', 'chunking', 'embedding', 'retrieval'];

/** The row belongs to a data screen; the shared header never changes height. */
export function DataNav({ current }) {
  return <nav className="data-nav" aria-label="데이터 준비 단계">{DATA_VIEWS.map(view =>
    <a key={view} href={href(view)} aria-current={current === view ? 'page' : undefined}>
      {plain(view)}<small>{glossary(view).term}</small>
    </a>)}</nav>;
}

import { useId } from 'react';

/** 같은 자료를 보는 명확한 보기 전환. 선택한 내용만 렌더링한다. */
export function StageViews({ label, items, value, onChange, children }) {
  const id = useId();
  return <div className="work-views">
    <div className="work-view-tabs" role="tablist" aria-label={label}>
      {items.map((item, index) => <button key={item.key} type="button" role="tab"
        id={`${id}-${item.key}`} aria-selected={value === item.key} aria-controls={`${id}-panel`}
        tabIndex={value === item.key ? 0 : -1} onClick={() => onChange(item.key)}
        onKeyDown={event => {
          const direction = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
          const target = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
            : direction ? (index + direction + items.length) % items.length : null;
          if (target === null) return;
          event.preventDefault();
          onChange(items[target].key);
          event.currentTarget.parentElement.children[target].focus();
        }}>{item.label}</button>)}
    </div>
    <div id={`${id}-panel`} role="tabpanel" aria-labelledby={`${id}-${value}`} className="work-view-content">
      {children}
    </div>
  </div>;
}

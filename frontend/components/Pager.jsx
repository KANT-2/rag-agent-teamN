import { Button } from "./ui.jsx";

export function Pager({ offset = 0, total = 0, limit = 20, onChange, busy = false, onPreviewNext }) {
  if (total <= limit) return null;
  const start = (offset + 1).toLocaleString("ko");
  const end = Math.min(offset + limit, total).toLocaleString("ko");
  return <div className="result-pagination">
    <span>{start}–{end} / {total.toLocaleString("ko")}</span>
    <div>
      <Button className="btn btn-sm" disabled={busy || !offset}
        onClick={() => onChange(Math.max(0, offset - limit))}>이전</Button>
      <Button className="btn btn-sm" disabled={busy || offset + limit >= total}
        onPointerEnter={onPreviewNext} onFocus={onPreviewNext} onClick={() => onChange(offset + limit)}>다음</Button>
    </div>
  </div>;
}

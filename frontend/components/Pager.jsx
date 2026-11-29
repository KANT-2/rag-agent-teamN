import { TextInput } from "./form.jsx";
import { Button } from "./ui.jsx";

export function Pager({ offset = 0, total = 0, limit = 20, onChange, busy = false, onPreviewNext }) {
  if (total <= limit) return null;
  const pages = Math.ceil(total / limit), page = Math.floor(offset / limit) + 1;
  const go = n => onChange((n - 1) * limit);
  function submit(event) {
    event.preventDefault();
    const n = event.currentTarget.elements.page.valueAsNumber;
    if (Number.isInteger(n) && n >= 1 && n <= pages) go(n);
  }
  return <nav className="result-pagination" aria-label="결과 페이지">
    <span>{(offset + 1).toLocaleString("ko")}–{Math.min(offset + limit, total).toLocaleString("ko")} / {total.toLocaleString("ko")}</span>
    <div>
      <Button size="small" disabled={busy || page <= 1} onClick={() => go(1)}>처음</Button>
      <Button size="small" disabled={busy || page <= 1} onClick={() => go(page - 1)}>이전</Button>
      <form onSubmit={submit} className="page-jump">
        <label><TextInput key={page} name="page" type="number" aria-label="페이지 번호" min="1" max={pages}
          required defaultValue={page} disabled={busy}/> / {pages}</label>
        <Button size="small" type="submit" disabled={busy}>이동</Button>
      </form>
      <Button size="small" disabled={busy || page >= pages} onPointerEnter={onPreviewNext}
        onFocus={onPreviewNext} onClick={() => go(page + 1)}>다음</Button>
      <Button size="small" disabled={busy || page >= pages} onClick={() => go(pages)}>마지막</Button>
    </div>
  </nav>;
}

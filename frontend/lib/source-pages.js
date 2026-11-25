/** Physical source pages are a range; only a citation's explicit page is a resolution. */
const validPage = (value) => Number.isInteger(value) && value > 0;

export function isCitationSource(source) {
  return Boolean(source && (Object.hasOwn(source, "exists_in_context") || Object.hasOwn(source, "page_matches")));
}

export function sourcePages(source, options = {}) {
  const item = source || {};
  const citation = options.citation ?? isCitationSource(item);
  if (citation && validPage(item.pdf_page)) return [item.pdf_page];
  const pages = [...new Set((item.pdf_pages || []).filter(validPage))].sort((a, b) => a - b);
  return pages.length ? pages : validPage(item.pdf_page) ? [item.pdf_page] : [];
}

function pageRange(pages) {
  const ranges = [];
  for (let i = 0; i < pages.length; i++) {
    const start = pages[i];
    let end = start;
    while (i + 1 < pages.length && pages[i + 1] === end + 1) end = pages[++i];
    ranges.push(start === end ? String(start) : `${start}–${end}`);
  }
  return ranges.join(", ");
}

export function sourcePageLabel(source, options = {}) {
  const citation = options.citation ?? isCitationSource(source);
  const pages = sourcePages(source, { citation });
  const range = pages.length ? `PDF ${pageRange(pages)}쪽` : "";
  return [range, citation && !validPage(source?.pdf_page) ? "인용 쪽 미확정" : ""].filter(Boolean).join(" · ");
}

export function sourcePrintedPages(source, options = {}) {
  const item = source || {};
  const citation = options.citation ?? isCitationSource(item);
  if (citation && validPage(item.pdf_page)) {
    if (item.printed_page) return [String(item.printed_page)];
    const index = (item.pdf_pages || []).indexOf(item.pdf_page);
    const value = index >= 0 ? item.printed_pages?.[index] : null;
    return value ? [String(value)] : [];
  }
  return (item.printed_pages?.length ? item.printed_pages : item.printed_page ? [item.printed_page] : [])
    .filter((value) => value != null && value !== "").map(String);
}

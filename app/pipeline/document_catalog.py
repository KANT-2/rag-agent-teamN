"""Read only PDF headers; never parse pages or consult execution storage."""
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=128)
def _page_count(path: str, modified_ns: int, size: int) -> int | None:
    import pymupdf
    try:
        with pymupdf.open(path) as document:
            return document.page_count
    except (RuntimeError, ValueError):
        return None


def document_info(path: Path) -> dict:
    stat = path.stat()
    pages = _page_count(str(path), stat.st_mtime_ns, stat.st_size)
    return {"filename": path.name, "page_count": pages, "bytes": stat.st_size}

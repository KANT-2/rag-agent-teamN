"""Condense a dual transcription only when its suffix reproduces the complete physical PDF page."""
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Annotated
from unicodedata import normalize

import pymupdf
from pydantic import Field, StringConstraints

from app.operators import operator
from app.operators.answer_ops import BudgetParams
from app.operators.excerpt_context_ops import _record
from app.operators.structured_page_budget import _APPENDIX, _original_page, _pack_page_parts


class VerifiedPdfParams(BudgetParams):
    original_hashes: dict[str, Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]] = Field(
        min_length=1, title="원본 PDF 파일명과 SHA-256"
    )


def _text_digest(text):
    normalized = "".join(normalize("NFC", text).split())
    return sha256(normalized.encode()).digest() if normalized else None


@lru_cache(maxsize=16)
def _page_digests(path, expected_digest, file_identity):
    # A replacing or rewritten source file must not inherit another file's verification.
    with Path(path).open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != expected_digest:
            return ()
        stream.seek(0)
        with pymupdf.open(stream=stream.read(), filetype="pdf") as pdf:
            return tuple(_text_digest(page.get_text("text")) for page in pdf)


@operator("context", "verified_pdf_page_budget", "원본 PDF와 일치하는 전사를 먼저 담기", VerifiedPdfParams,
          "PDF 해시와 물리 페이지의 전체 추출 문자를 확인한 전사만 먼저 담고, 남은 예산으로 전체 정리 페이지를 복원합니다.")
def verified_pdf_page_budget(hits, p: VerifiedPdfParams, ctx):
    from app.pipeline.offline import list_pdfs

    paths = {path.name: path for path in list_pdfs() if path.name in p.original_hashes}

    def select(hit):
        if not _original_page(hit, ctx.idx):
            return None
        marker = _APPENDIX.search(hit.text)
        path = paths.get(hit.source_file)
        if marker is None or path is None:
            return None
        number = hit.pdf_pages[0]
        stat = path.stat()
        identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        digests = _page_digests(str(path), p.original_hashes[path.name], identity)
        suffix = _text_digest(hit.text[marker.end():])
        if suffix is None or not (1 <= number <= len(digests)) or suffix != digests[number - 1]:
            return None
        return _record(hit, marker.end(), len(hit.text))

    return _pack_page_parts(hits, p, ctx, select)

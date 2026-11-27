"""Select a registered stream policy without embedding document rules in the engine."""
from __future__ import annotations

from typing import TYPE_CHECKING

from app import operators
from app.core.chunking.stream import DocStream, build_stream
from app.schemas.models import Document, DocumentPage

if TYPE_CHECKING:
    from app.config import ChunkingSpec


def document_stream(document: Document, pages: list[DocumentPage], spec: "ChunkingSpec") -> DocStream:
    if spec.stream is None:
        return build_stream(document, pages, skip_front_matter=spec.skip_front_matter)
    op = operators.get("stream", spec.stream.op)
    return op.fn(document, pages, op.parse(spec.stream.params))

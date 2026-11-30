"""Use source-bound, frozen chunk context for retrieval. Preserve the original passage for answers."""
from hashlib import sha256

from pydantic import BaseModel, Field

from app.operators import operator
from app.operators.represent_ops import TextParams, text
from app.schemas.models import Chunk
from app.storage import input_blobs
from app.storage.input_blobs import InputRef


class SourceContext(BaseModel):
    document: str
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    prefix: str = Field(min_length=1)


class ContextCatalog(BaseModel):
    documents: list[str] = Field(min_length=1)
    chunks: dict[str, SourceContext]


class ContextPrefixParams(BaseModel):
    content_ref: InputRef
    base: TextParams = Field(default_factory=TextParams)


@operator('represent', 'contextual_prefix', '청크별 문서 맥락을 검색 입력에 추가', ContextPrefixParams,
          '원문 해시로 검증한 설명을 BM25 또는 임베딩 입력 앞에 붙입니다. 검색 결과로 읽는 본문은 원본 청크를 사용합니다.')
def contextual_prefix(units: list[Chunk], p: ContextPrefixParams, ctx=None) -> list[str]:
    catalog = ContextCatalog.model_validate_json(input_blobs.get(p.content_ref))
    documents = set(catalog.documents)
    selected = {unit.chunk_id for unit in units if unit.source_file in documents}
    if set(catalog.chunks) != selected:
        raise ValueError('문서 맥락 자료와 현재 색인 청크가 일치하지 않습니다.')
    baseline = text(units, p.base, ctx)
    output = []
    for unit, search_text in zip(units, baseline, strict=True):
        entry = catalog.chunks.get(unit.chunk_id)
        if entry is None:
            output.append(search_text)
            continue
        if entry.document != unit.source_file or sha256(unit.text.encode()).hexdigest() != entry.source_sha256:
            raise ValueError(f'청크의 출처 또는 본문이 문서 맥락 자료와 다릅니다: {unit.chunk_id}')
        if not entry.prefix.strip():
            raise ValueError(f'빈 문서 맥락: {unit.chunk_id}')
        output.append(entry.prefix.strip() + '\n' + search_text)
    return output

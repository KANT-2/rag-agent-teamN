"""설정 검사 오류(pydantic ValidationError) → 화면에 보여 줄 문장. 파이프라인 설정과 연산자 파라미터가 함께 쓴다."""
from __future__ import annotations

from pydantic import BaseModel, ValidationError

# 파이프라인 설정 검사(check_pipeline)가 만드는 오류 메시지의 첫 낱말.
# 이런 메시지는 어디가 틀렸는지 이미 말하므로 위치를 덧붙이지 않는다.
_PLACES = ("청킹", "인덱스", "검색", "후처리", "파싱", "질문", "문맥", "프롬프트", "답변", "검증")


def readable_errors(exc: ValidationError, model: type[BaseModel] | None = None) -> list[str]:
    """오류마다 '위치: 메시지'. 위치는 model 필드의 title(화면 라벨)이 있으면 그것, 없으면 점으로 이은 경로."""
    out = []
    for e in exc.errors(include_url=False):
        msg = str(e["msg"]).removeprefix("Value error, ")
        loc = [str(x) for x in e["loc"] if not str(x).startswith("function-")]
        field = model.model_fields.get(loc[0]) if model is not None and loc else None
        where = (field.title if field is not None else None) or ".".join(loc)
        out.append(f"{where}: {msg}" if where and not msg.startswith(_PLACES) else msg)
    return out

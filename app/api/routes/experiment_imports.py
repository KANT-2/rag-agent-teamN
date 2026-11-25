"""로그인한 사용자가 로컬 실험 결과를 공용 Lab에 등록한다."""
import json
import binascii
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.exc import IntegrityError, StatementError
from app.api.deps import Owner, http_errors
from app.api.http import read_body
from app.experiments.transfer import Bundle, register

router = APIRouter(prefix="/experiment-imports")


@router.post("", status_code=201)
async def import_result(request: Request, owner: Owner) -> dict:
    raw = await read_body(request, 100 * 1024 * 1024)
    if raw is None:
        raise HTTPException(413, "100MB 이하의 등록 파일을 선택하세요.")
    try:
        with http_errors():
            return register(Bundle.model_validate_json(raw), owner)
    except (binascii.Error, UnicodeError, json.JSONDecodeError, IntegrityError, StatementError, TypeError, KeyError) as error:
        raise HTTPException(422, "등록 파일의 JSON 또는 바이너리 데이터가 올바르지 않습니다.") from error

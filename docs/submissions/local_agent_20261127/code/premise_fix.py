"""N3c (11/26, 로컬 전용): ADF 행·'ADF 모델(에)만 해당' 각주에 설명서 원문의 ADF 적용 모델 목록을 붙인다.
원인(전제 오류 진단): 잉크젯 'ADF 최대 20매' 행은 모델 목록이 다음 쪽으로 넘어가 조각에 없고, 레이저 'ADF 최대 50매' 행은 목록이 옆 칸 글과 섞여 깨지며,
ADF 폭·길이 행은 'ADF 모델에만 해당' 각주뿐이라, AI가 ADF 없는 모델에도 값을 답한다.
목록은 설명서 사양 쪽 원문 그대로(레이저 617쪽 ADF 행, 잉크젯 453쪽 ADF 너비 행). 재정렬·N3 뒤 post 단계라 검색 순위·최종 4개·색인은 그대로.

채택 기준 (실행 전 고정, 11/26 16:30):
 ① ADF 전제 틀림 문항(F01F, F08F, N13) 점수 합: B > A
 ② ADF 전제 맞음 문항(F01T, F08T, N14)과 나머지 전제 맞음 문항: B가 A보다 낮은 문항 0개
 ③ ADF와 무관한 전제 틀림 문항: B가 A보다 낮은 문항 1개 이하
 ④ 회귀: 개발·연습 세트 중 이 변경으로 문맥 글이 바뀌는 문항이 있으면 그 문항만 짝 비교해 손해 0
 ⑤ 문항당 토큰 증가 2% 이내"""
import re

from pydantic import BaseModel

from app.operators import operator

ADF_MODELS = {
    "MAN-LASER-CVL2508": "DCP-L2640DW/MFC-L2800DW/MFC-L2805DW/MFC-L2820DW/MFC-L2885DW/MFC-L2880DW/MFC-L2880DWXL/MFC-L2920DW",
    "MAN-INKJET-CVT830": "DCP-T730DW/DCP-T735DW/DCP-T830DW/DCP-T835DW/MFC-T930DW/MFC-T935DW",
}
_ROW = re.compile(r"(자동 문서 공급장치\(ADF\)\s*최대 \d+매)")
_NOTE = re.compile(r"ADF 모델(에)?만 해당")
STATS = {"chunks": 0}
# N3c+ (11/26 저녁): 잉크젯 사양 453쪽(PDF 459) '다용도 용지함'·'수동 급지 슬롯' 행도 모델 목록이 옆 칸 용지 크기 글과 섞여 깨진다.
# 목록은 설명서 원문 그대로(다용도 용지함: DCP-T830DW/DCP-T835DW/MFC-T930DW/MFC-T935DW, 수동 급지 슬롯: 453~454쪽에 걸친 DCP-T530DW~DCP-T735DW).
TRAY_ROWS = {
    "MAN-INKJET-CVT830": [
        (re.compile(r"(?m)^(다용도 용지함)(\s*\d?\s*용지 유형)"), "DCP-T830DW/DCP-T835DW/MFC-T930DW/MFC-T935DW"),
        (re.compile(r"(?m)^(수동 급지 슬롯)(\s*용지 유형)"), "DCP-T530DW/DCP-T535DW/DCP-T536DW/DCP-T730DW/DCP-T735DW"),
    ],
}
def annotate(text: str, doc: str, tray: bool = False) -> str:
    models = ADF_MODELS.get(doc)
    if not models:
        return text
    text = _ROW.sub(lambda m: f"{m.group(1)} [ADF 적용 모델: {models}]", text)
    text = _NOTE.sub(lambda m: f"ADF 모델({models}){m.group(1) or ''}만 해당", text)
    if tray:
        for pat, ms in TRAY_ROWS.get(doc, []):
            text = pat.sub(lambda m, ms=ms: f"{m.group(1)} [적용 모델: {ms}]{m.group(2)}", text)
    return text


class Params(BaseModel):
    pass


@operator("post", "adf_scope", "ADF 적용 모델 명시 (시험용)", Params,
          "ADF 행·'ADF 모델만 해당' 각주에 설명서 원문의 ADF 적용 모델 목록을 붙인다 (순위·쪽 출처 그대로)", result_level="mixed")
def adf_scope(hits, p: Params, ctx):
    out = []
    for h in hits:
        new = annotate(h.text, h.document_id)
        if new != h.text:
            STATS["chunks"] += 1
            out.append(h.model_copy(update={"text": new}))
        else:
            out.append(h)
    return out


@operator("post", "adf_scope2", "ADF·용지함 적용 모델 명시 (시험용)", Params,
          "N3c + 잉크젯 다용도 용지함·수동 급지 슬롯 행에 원문 적용 모델 목록 (순위·쪽 출처 그대로)", result_level="mixed")
def adf_scope2(hits, p: Params, ctx):
    out = []
    for h in hits:
        new = annotate(h.text, h.document_id, tray=True)
        out.append(h.model_copy(update={"text": new}) if new != h.text else h)
    return out


def cfg(base, name: str):
    """base(v2 + N3)에 변형을 붙인다. 'n3c' → ADF 적용 모델 명시, 'n3c2' → ADF + 용지함 행(N3c+)."""
    d = base.model_dump(mode="json")
    op = {"n3c": "adf_scope", "n3c2": "adf_scope2"}[name]
    d["post"] = list(d["post"]) + [{"op": op, "params": {}}]
    return type(base).model_validate(d)

from hashlib import sha256
from types import SimpleNamespace

import pymupdf

from app.core.chunking.chunkers import approx_token_count
from app.operators.verified_pdf_context import VerifiedPdfParams, verified_pdf_page_budget
from tests.test_contextual_repair import passage


def test_complete_physical_page_proof_and_source_offsets(tmp_path,monkeypatch):
    path=tmp_path/"manual.pdf"
    with pymupdf.open() as pdf:
        page=pdf.new_page()
        page.insert_text((40,80),"Press Start and hold the cover open.")
        pdf.save(path)
    with pymupdf.open(path) as pdf:
        raw=pdf[0].get_text("text")
    text="Editorial description of the diagram and of the individual switches. "*6+"\n## 같은 페이지의 PDF 원문\n"+raw
    hit=passage("p",1,text)
    ctx=SimpleNamespace(idx=SimpleNamespace(by_id={"p":hit}))
    monkeypatch.setattr("app.pipeline.offline.list_pdfs",lambda:[path])
    config=VerifiedPdfParams(max_tokens=approx_token_count(raw.strip())+1, original_hashes={path.name:sha256(path.read_bytes()).hexdigest()})
    records,_=verified_pdf_page_budget([hit],config,ctx)
    assert len(records)==1 and records[0].source_chunk_id=="p" and records[0].text==raw.strip()
    assert hit.text[records[0].char_start-100:records[0].char_end-100]==raw.strip()
    # A partial transcript or different physical original has no certified abridgement.
    partial=hit.model_copy(update={"text":text[:-8]})
    missing,_=verified_pdf_page_budget([partial],config,SimpleNamespace(idx=SimpleNamespace(by_id={"p":partial})))
    assert not missing
    unverified,_=verified_pdf_page_budget([hit],config.model_copy(update={"original_hashes":{path.name:"0"*64}}),ctx)
    assert not unverified

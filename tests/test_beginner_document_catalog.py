import pymupdf
from app.pipeline.document_catalog import document_info


def make_pdf(path, pages):
    with pymupdf.open() as pdf:
        for _ in range(pages):
            pdf.new_page()
        pdf.save(path)


def test_document_size_metadata_and_invalidation(tmp_path):
    path = tmp_path / 'tiny.pdf'
    make_pdf(path, 2)
    assert document_info(path)['page_count'] == 2
    path.unlink()
    make_pdf(path, 4)
    assert document_info(path)['page_count'] == 4
    assert document_info(path)['bytes'] == path.stat().st_size


def test_unreadable_document_keeps_catalog_available(tmp_path):
    path = tmp_path / 'broken.pdf'
    path.write_bytes(b'not a pdf')
    assert document_info(path)['page_count'] is None


def test_work_catalog_preserves_filename_contract(tmp_path, monkeypatch, test_cfg):
    from app.experiments.workbench import records
    path = tmp_path / 'tiny.pdf'
    make_pdf(path, 1)
    monkeypatch.setattr(records, 'list_pdfs', lambda: [path])
    monkeypatch.setattr(records, 'baseline_config', lambda: test_cfg)
    catalog = records.catalog()
    assert catalog['documents'] == ['tiny.pdf']
    assert catalog['document_info'][0]['page_count'] == 1

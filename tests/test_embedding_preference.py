from app.experiments import embedding_catalog


def test_free_versions_require_all_embedders_to_be_local():
    assert embedding_catalog.local_only({"provider":"sentence_transformers"})
    assert embedding_catalog.local_only({"provider":"hash"})
    assert not embedding_catalog.local_only({"provider":"openai"})
    assert not embedding_catalog.local_only({"providers":["sentence_transformers","openai"]})
    assert not embedding_catalog.local_only({"providers":[]})


def test_local_preference_filters_before_paging_even_if_older_than_100_cloud_versions(monkeypatch):
    def record(key, provider, status="done"):
        return {"record_id":key,"version":key,"filename":"manual.pdf","model":"model","models":["model"],
                "sources":[],"provider":provider,"status":status,"created_at":"2026-11-25","created_by":"local"}
    remote=[record(f"remote-{i}","openai") for i in range(101)]
    local=record("older-local","sentence_transformers")
    monkeypatch.setattr(embedding_catalog,"catalog_records",lambda owner:[record("pending-local","hash","running"),*remote,local])
    selected=embedding_catalog.list_versions("local",offset=0,limit=1,status="done",free_only=True)
    assert selected["records"] == [local]
    assert selected["total"]==1
    all_versions=embedding_catalog.list_versions("local",offset=0,limit=1,status="done")
    assert all_versions["records"][0]["record_id"]=="remote-0"

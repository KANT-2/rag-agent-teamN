"""작업 종류·진행 단계와 노선도 역을 한 곳에서 연결한다."""
STATIONS = {
    "pdf_parsing": ("pdf", "문서 읽기"),
    "query_processing": ("retrieval", "찾아보기"), "query_embedding": ("retrieval", "찾아보기"),
    "dense": ("retrieval", "찾아보기"), "citation_validation": ("validation", "근거 확인"),
    "parse": ("pdf", "문서 읽기"), "pdf": ("pdf", "문서 읽기"),
    "chunking": ("chunking", "조각 나누기"),
    "embed": ("embedding", "검색용 변환"), "embedding": ("embedding", "검색용 변환"),
    "query": ("retrieval", "찾아보기"), "bm25": ("retrieval", "찾아보기"),
    "retrieval": ("retrieval", "찾아보기"), "search": ("retrieval", "찾아보기"),
    "generation": ("generation", "답 쓰기"), "validation": ("validation", "근거 확인"),
    "run_experiment": ("experiments", "비교 결과"),
}


def station_for_job(job: dict) -> dict:
    if job.get("kind") == "remote_import":
        return {"key": "imports", "name": "원격 가져오기"}
    stage = job.get("failed_stage") or job.get("stage") or job.get("payload", {}).get("stage")
    if stage and "/" in stage:
        stage = stage.split("/")[-1]
    if stage not in STATIONS:
        message = (job.get("progress") or {}).get("message", "")
        stage = next((key for prefix, key in (("파싱:", "parse"), ("청킹:", "chunking"),
                     ("임베딩:", "embed"), ("Qdrant", "embed"), ("인덱스 '", "embed"))
                      if message.startswith(prefix)), None)
    stage = stage or ("run_experiment" if job.get("kind") == "run_experiment" else "embed")
    key, name = STATIONS.get(stage, STATIONS["embed"])
    return {"key": key, "name": name}

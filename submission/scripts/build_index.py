"""PDF 2개 → 조각 → 임베딩·BM25 색인 (index/ 폴더, Git 제외).

  python scripts/build_index.py --chunks-only   # 조각만 만들고 통계 보기 (API 호출 없음)
  python scripts/build_index.py                 # 조각 + 임베딩 + BM25 토큰까지

같은 PDF(SHA-256 확인)와 같은 코드면 언제 다시 돌려도 같은 조각이 나온다.
"""

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from rag_agent.config import EMBEDDING_MODEL, INDEX_DIR  # noqa: E402
from rag_agent.ingest.chunker import chunk_document  # noqa: E402

KST = timezone(timedelta(hours=9))


def load_manifest() -> dict:
    return json.loads((ROOT / "data" / "manifest.json").read_text(encoding="utf-8"))


def verify_pdf(entry: dict) -> Path:
    path = ROOT / "data" / "raw" / entry["file_name"]
    if not path.exists():
        sys.exit(f"PDF 없음: {path} (README 의 받는 방법 참고)")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha != entry["expected_sha256"]:
        sys.exit(f"SHA-256 불일치: {path.name}")
    return path


def embed_all(texts: list[str], batch: int = 64) -> tuple[np.ndarray, dict]:
    from rag_agent.llm import embed_texts

    vecs, usage = [], {"input_tokens": 0, "calls": 0}
    for i in range(0, len(texts), batch):
        v, tokens = embed_texts(texts[i : i + batch])
        vecs.append(v)
        usage["input_tokens"] += tokens
        usage["calls"] += 1
        print(f"  임베딩 {min(i + batch, len(texts))}/{len(texts)}", end="\r")
    print()
    return np.vstack(vecs).astype(np.float32), usage


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks-only", action="store_true")
    args = ap.parse_args()

    manifest = load_manifest()
    all_chunks = []
    for entry in manifest["documents"]:
        path = verify_pdf(entry)
        t0 = time.time()
        chunks = chunk_document(str(path), entry["document_id"])
        for c in chunks:
            c.extra = {
                "document_type": entry["document_type"],
                "source_url": entry["source_url"],
                "version": f'{manifest["dataset_version"]} (PDF {entry["pdf_mod_date"]})',
                "collected_at": entry["collected_at"],
            }
        print(f"{entry['document_id']}: 조각 {len(chunks)}개 ({time.time() - t0:.1f}s)")
        per_model = Counter(m for c in chunks for m in c.applicable_models)
        print("   모델별 조각 수:", dict(per_model))
        print("   모델 한정 조각:", sum(c.model_restricted for c in chunks))
        lens = sorted(len(c.text) for c in chunks)
        print(f"   본문 길이 중앙값 {lens[len(lens) // 2]}자, 최대 {lens[-1]}자")
        all_chunks += chunks

    INDEX_DIR.mkdir(exist_ok=True)
    with (INDEX_DIR / "chunks.jsonl").open("w", encoding="utf-8") as f:
        for c in all_chunks:
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")
    print(f"저장: {INDEX_DIR / 'chunks.jsonl'} ({len(all_chunks)}개)")
    if args.chunks_only:
        return

    from rag_agent.tokenize_ko import tokenize

    t0 = time.time()
    tokens = [tokenize(c.header + "\n" + c.text) for c in all_chunks]
    (INDEX_DIR / "bm25_tokens.json").write_text(json.dumps(tokens, ensure_ascii=False), encoding="utf-8")
    print(f"BM25 토큰 저장 ({time.time() - t0:.1f}s)")

    t0 = time.time()
    vecs, usage = embed_all([c.header + "\n" + c.text for c in all_chunks])
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    np.save(INDEX_DIR / "embeddings.npy", vecs)
    print(f"임베딩 저장 {vecs.shape} ({time.time() - t0:.1f}s), 입력 토큰 {usage['input_tokens']:,}")

    meta = {
        "built_at": datetime.now(KST).isoformat(timespec="seconds"),
        "dataset_version": manifest["dataset_version"],
        "documents": {d["document_id"]: d["sha256"] for d in manifest["documents"]},
        "embedding_model": EMBEDDING_MODEL,
        "embedding_usage": usage,
        "n_chunks": len(all_chunks),
    }
    (INDEX_DIR / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("완료:", meta)


if __name__ == "__main__":
    main()

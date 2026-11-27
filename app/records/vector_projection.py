"""Read-only, complete two-dimensional PCA of a record's immutable vector asset.

Axes come from exact SVD of centered, unstandardized stored values. The sign of
an axis is fixed by its largest loading; no sampling or new embedding is used.
Only the small coordinates are cached, never a copy of the embedding matrix.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import RLock

import numpy as np

from app.records import store

MAX_ROWS = 20_000
MAX_DIMENSIONS = 4_096
MAX_ELEMENTS = 8_000_000
MAX_SVD_DIMENSION = 2_048
MAX_ASSET_BYTES = 128 * 1024 * 1024
MAX_METADATA_BYTES = 64 * 1024 * 1024
MAX_METADATA_ROWS = 100_000
_lock = RLock()


@dataclass(frozen=True)
class Projection:
    shape: tuple[int, int]
    coordinates: np.ndarray
    ratios: tuple[float, float]
    degenerate: str | None


def _pca(array: np.ndarray) -> Projection:
    if array.ndim != 2 or array.dtype.kind not in 'fiu':
        raise ValueError('실수로 이루어진 행·열 벡터 배열만 좌표로 표시할 수 있습니다.')
    n, d = array.shape
    if d == 0:
        raise ValueError('차원이 없는 배열은 임베딩 좌표로 표시할 수 없습니다.')
    if (n > MAX_ROWS or d > MAX_DIMENSIONS or n * d > MAX_ELEMENTS
            or min(n, d) > MAX_SVD_DIMENSION):
        raise ValueError('전체 PCA 표시 한도(2만 행·4096차원·800만 값·분해 차원 2048)를 넘었습니다. 원본 벡터 파일로 분석할 수 있습니다.')
    coordinates = np.zeros((n, 2), dtype=np.float64)
    if n == 0:
        return Projection((n, d), coordinates, (0., 0.), 'empty')
    with np.errstate(over='ignore', invalid='ignore'):
        values = np.array(array, dtype=np.float64, order='C', copy=True)
    if not np.isfinite(values).all():
        raise ValueError('벡터에 NaN·무한대 또는 표시 범위를 넘는 값이 있습니다.')
    if n == 1:
        return Projection((n, d), coordinates, (0., 0.), 'single_row')
    # Uniform scaling protects centering/variance from overflow and does not
    # change PCA axes. Coordinates are restored to the original value scale.
    scale = float(np.max(np.abs(values)))
    if scale == 0 or np.array_equal(values, np.broadcast_to(values[0], values.shape)):
        return Projection((n, d), coordinates, (0., 0.), 'constant')
    values /= scale
    values -= values.mean(axis=0)
    energy = float(np.einsum('ij,ij->', values, values))
    if energy == 0:
        return Projection((n, d), coordinates, (0., 0.), 'constant')
    try:
        _, singular, axes = np.linalg.svd(values, full_matrices=False)
    except np.linalg.LinAlgError as exc:
        raise ValueError('이 벡터 배열의 PCA 축을 계산할 수 없습니다.') from exc
    count = min(2, len(singular))
    axes = axes[:count]
    signs = np.sign(axes[np.arange(count), np.argmax(np.abs(axes), axis=1)])
    axes *= signs[:, None]
    with np.errstate(over='ignore', invalid='ignore'):
        coordinates[:, :count] = (values @ axes.T) * scale
    if not np.isfinite(coordinates).all():
        raise ValueError('투영된 좌표가 표시할 수 있는 숫자 범위를 넘었습니다.')
    ratios = np.zeros(2, dtype=np.float64)
    ratios[:count] = singular[:count] ** 2 / energy
    coordinates.setflags(write=False)
    return Projection((n, d), coordinates, tuple(float(v) for v in ratios),
                      'rank_one' if count == 1 or ratios[1] < np.finfo(float).eps else None)


@lru_cache(maxsize=4)
def _cached_projection(sha256: str, local_path: str) -> Projection:
    # file_path already resolved an enrolled, verified content-addressed blob.
    # The digest is part of the key even when test/storage roots change.
    try:
        array = np.load(local_path, mmap_mode='r', allow_pickle=False)
    except (ValueError, OSError, EOFError) as exc:
        raise ValueError('저장된 NumPy 벡터 파일을 안전하게 읽을 수 없습니다.') from exc
    if not isinstance(array, np.ndarray):
        if hasattr(array, 'close'):
            array.close()
        raise ValueError('단일 NumPy 배열 파일만 좌표로 표시할 수 있습니다.')
    return _pca(array)


def _metadata_rows(record_id: str, path: str):
    entry = store.file_entry(record_id, path)
    if entry['bytes'] > MAX_METADATA_BYTES:
        raise ValueError('원문 연결 파일이 좌표 표시 한도를 넘었습니다.')
    with store.file_path(record_id, path).open(encoding='utf-8') as stream:
        for count, line in enumerate(stream):
            if count >= MAX_METADATA_ROWS:
                raise ValueError('원문 연결 파일의 행 수가 좌표 표시 한도를 넘었습니다.')
            if line.strip():
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeError) as exc:
                    raise ValueError('원문 연결 파일의 행을 읽을 수 없습니다.') from exc
                if not isinstance(row, dict):
                    raise ValueError('원문 연결 파일은 객체 행이어야 합니다.')
                yield row


def _provenance(record_id: str, path: str, n: int, files: dict) -> dict[int, dict]:
    if path != 'index/vectors.npy' or 'index/vector_manifest.jsonl' not in files:
        return {}
    by_row = {}
    keys = ('chunk_id', 'document_id', 'source_file', 'pdf_pages', 'section_title', 'index')
    for item in _metadata_rows(record_id, 'index/vector_manifest.jsonl'):
        row = item.get('vector_row')
        if not isinstance(row, int) or isinstance(row, bool) or not 0 <= row < n:
            raise ValueError('벡터 원문 연결의 행 번호가 배열 범위와 맞지 않습니다.')
        if row in by_row:
            raise ValueError('벡터 원문 연결에 같은 행 번호가 중복되어 있습니다.')
        by_row[row] = {key: item[key] for key in keys if key in item}
        if not by_row[row].get('pdf_pages') and item.get('pdf_page') is not None:
            by_row[row]['pdf_pages'] = [item['pdf_page']]
    needed = {item.get('chunk_id') for item in by_row.values()
              if not item.get('source_file') or not item.get('pdf_pages')}
    if needed and 'index/chunks.jsonl' in files:
        chunks = {item.get('chunk_id'): {key: item[key] for key in keys if key in item}
                  for item in _metadata_rows(record_id, 'index/chunks.jsonl') if item.get('chunk_id') in needed}
        by_row = {row: {**chunks.get(item.get('chunk_id'), {}), **item} for row, item in by_row.items()}
    return by_row


def project(record_id: str, path: str = 'index/vectors.npy', *, compact: bool = False) -> dict:
    if not path.endswith('.npy'):
        raise ValueError('NumPy 배열 파일만 좌표로 표시할 수 있습니다.')
    record = store.get_record(record_id)
    entry = store.file_entry(record_id, path)
    if entry['bytes'] > MAX_ASSET_BYTES:
        raise ValueError('벡터 파일이 전체 좌표 표시의 용량 한도를 넘었습니다.')
    local_path = store.file_path(record_id, path)
    # Serialize cache misses to bound concurrent SVD memory and avoid duplicate
    # work when several source comparisons request the same immutable vectors.
    with _lock:
        result = _cached_projection(entry['sha256'], str(local_path))
    n, d = result.shape
    mapping = _provenance(record_id, path, n, record['manifest']['files'])
    points = [{'row': row, 'x': float(x), 'y': float(y), 'source_file': None, 'pdf_pages': [],
               **mapping.get(row, {})} for row, (x, y) in enumerate(result.coordinates)]
    linked = sum(bool(point.get('source_file') and point.get('pdf_pages')) for point in points)
    response = {'path': path, 'method': 'pca', 'algorithm': 'exact_svd', 'shape': [n, d],
            'components': 2, 'centered': True, 'standardized': False, 'approximate': False,
            'explained_variance_ratio': list(result.ratios), 'points': points,
            'total': n, 'included': n, 'complete': True, 'sampled': False,
            'metadata_complete': linked == n, 'metadata_linked': linked, 'degenerate': result.degenerate}

    if compact:
        sources, source_ids = [], {}
        compact_points = []
        for point in points:
            source = point.get('source_file')
            if source is not None and not isinstance(source, str):
                raise ValueError('벡터의 원문 파일명이 올바르지 않습니다.')
            if source not in source_ids:
                source_ids[source] = len(sources)
                sources.append({'source_file':source})
            compact_points.append([float(format(point['x'],'.8g')),float(format(point['y'],'.8g')),source_ids[source]])
        response.update(format='xy_source',sources=sources,points=compact_points,
                        coordinate_significant_digits=8,row_index='array_index')
    return response

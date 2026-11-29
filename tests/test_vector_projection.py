"""PCA must use every stored row and preserve the row-to-document link."""
from io import BytesIO

import numpy as np
import pytest


def recorded(lab_env, array, mapping=None, chunks=None, extra=None):
    from app.records.files import RecordWriter
    from app.records import store
    writer = RecordWriter(lab_env/'projection')
    stream = BytesIO()
    np.save(stream, array, allow_pickle=True)
    writer.write_bytes('index/vectors.npy', stream.getvalue())
    if mapping is not None:
        writer.write_jsonl('index/vector_manifest.jsonl', mapping)
    if chunks is not None:
        writer.write_jsonl('index/chunks.jsonl', chunks)
    if extra:
        writer.write_bytes('files/invalid.npy', extra)
    manifest = writer.finish(kind='attachment', title='PCA 원문 연결', author='alice',
                             created_at='2026-11-27T00:00:00Z')
    store.ingest_directory(writer.dir, 'alice')
    return manifest.record_id


def test_projection_is_complete_centered_exact_pca_with_shuffled_provenance(lab_env):
    from app.records.vector_projection import project
    array = np.array([[1., 0., 3.], [2., 1., 4.], [0., 3., -1.], [-1., 2., 2.]])
    mapping = [{'vector_row': row, 'chunk_id': f'chunk{row}', 'source_file': f'{row}.pdf',
                'pdf_pages': [row+1]} for row in [2, 0, 3, 1]]
    rid = recorded(lab_env, array, mapping)
    result = project(rid)
    points = result['points']
    assert result['shape'] == [4, 3] and result['complete'] and not result['sampled']
    assert result['included'] == result['total'] == result['metadata_linked'] == 4
    assert result['metadata_complete'] and not result['approximate']
    assert [(p['row'], p['source_file'], p['pdf_pages']) for p in points] == [
        (row, f'{row}.pdf', [row+1]) for row in range(4)]
    centered = array-array.mean(axis=0)
    _, singular, axes = np.linalg.svd(centered, full_matrices=False)
    axes = axes[:2]
    axes *= np.sign(axes[np.arange(2), np.argmax(np.abs(axes), axis=1)])[:, None]
    expected = centered@axes.T
    actual = np.array([[p['x'], p['y']] for p in points])
    np.testing.assert_allclose(actual, expected, atol=1e-12)
    np.testing.assert_allclose(result['explained_variance_ratio'], singular[:2]**2/(singular**2).sum())
    assert project(rid) == result


@pytest.mark.parametrize('array,status,ratios', [
    (np.empty((0, 3)), 'empty', [0., 0.]),
    (np.array([[9., 2.]]), 'single_row', [0., 0.]),
    (np.full((7, 2), [2., 3.]), 'constant', [0., 0.]),
    (np.array([[1.], [2.], [3.]]), 'rank_one', [1., 0.]),
])
def test_empty_single_constant_and_single_dimension_are_explicit(lab_env, array, status, ratios):
    from app.records.vector_projection import project
    result = project(recorded(lab_env, array))
    assert result['degenerate'] == status
    np.testing.assert_allclose(result['explained_variance_ratio'], ratios)
    assert result['included'] == len(array)
    coordinates = np.array([[p['x'], p['y']] for p in result['points']])
    if status != 'rank_one':
        assert not coordinates.any()
    else:
        np.testing.assert_allclose(coordinates[:, 1], 0)


@pytest.mark.parametrize('array', [np.ones(3), np.empty((2, 0)), np.array([[np.nan, 1.]]),
    np.array([[np.inf]]), np.array([[1+2j]]), np.array([['text']], dtype=object)])
def test_unsafe_or_nonfinite_arrays_are_rejected(lab_env, array):
    from app.records.vector_projection import project
    with pytest.raises(ValueError):
        project(recorded(lab_env, array))


def test_provenance_falls_back_to_chunks_without_fabricating_missing_links(lab_env):
    from app.records.vector_projection import project
    rid = recorded(lab_env, np.eye(3), [{'vector_row': 2, 'chunk_id': 'last'},
        {'vector_row': 0, 'chunk_id': 'first'}], [{'chunk_id': 'last', 'source_file': 'last.pdf', 'pdf_pages': [9]}])
    result = project(rid)
    assert result['points'][2]['source_file'] == 'last.pdf'
    assert result['points'][2]['pdf_pages'] == [9]
    assert result['points'][0]['source_file'] is None
    assert result['points'][1]['source_file'] is None
    assert not result['metadata_complete'] and result['metadata_linked'] == 1


@pytest.mark.parametrize('mapping', [[{'vector_row': 4}], [{'vector_row': 0}, {'vector_row': 0}],
                                    [{'vector_row': True}], [{'vector_row': '0'}]])
def test_invalid_provenance_row_identity_is_rejected(lab_env, mapping):
    from app.records.vector_projection import project
    rid = recorded(lab_env, np.eye(3), mapping)
    with pytest.raises(ValueError):
        project(rid)


def test_limits_are_explicit_and_cached_by_immutable_vector_content(lab_env, monkeypatch):
    from app.records import vector_projection as vp
    rid = recorded(lab_env, np.eye(3))
    vp._cached_projection.cache_clear()
    original = np.linalg.svd
    calls = []
    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(np.linalg, 'svd', counted)
    vp.project(rid)
    vp.project(rid)
    assert len(calls) == 1
    vp._cached_projection.cache_clear()
    monkeypatch.setattr(vp, 'MAX_ELEMENTS', 4)
    with pytest.raises(ValueError, match='한도'):
        vp.project(rid)
    assert len(calls) == 1


def test_api_uses_existing_authorization_and_enrolled_files_only(lab_env, monkeypatch):
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    rid = recorded(lab_env, np.eye(3), extra=b'not a numpy file')
    monkeypatch.setenv('GOOGLE_OAUTH_ENABLED', '0')
    with TestClient(create_app()) as client:
        response = client.get(f'/api/replays/{rid}/vector-projection')
        assert response.status_code == 200 and len(response.json()['points']) == 3
        assert client.get(f'/api/replays/{rid}/vector-projection', params={'path':'../outside.npy'}).status_code == 404
        assert client.get(f'/api/replays/{rid}/vector-projection', params={'path':'files/invalid.npy'}).status_code == 422
        assert client.get('/api/replays/missing/vector-projection').status_code == 404
        assert client.get(f'/api/replays/{rid}/vector-projection',headers={'Authorization':'Bearer rlab_invalid'}).status_code == 401


def test_compact_projection_keeps_every_row_and_default_contract(lab_env):
    from app.records.vector_projection import project
    rid=recorded(lab_env,np.eye(3),[{'vector_row':row,'source_file':'a.pdf' if row<2 else 'b.pdf','pdf_pages':[row+1]} for row in range(3)])
    full=project(rid);compact=project(rid,compact=True)
    assert isinstance(full['points'][0],dict) and 'format' not in full
    assert compact['format']=='xy_source' and compact['row_index']=='array_index'
    assert compact['included']==compact['total']==3 and compact['complete']
    assert compact['sources']==[{'source_file':'a.pdf'},{'source_file':'b.pdf'}]
    for row,(x,y,source) in enumerate(compact['points']):
        assert abs(x-full['points'][row]['x'])<1e-8 and abs(y-full['points'][row]['y'])<1e-8
        assert compact['sources'][source]['source_file']==full['points'][row]['source_file']
    assert compact['explained_variance_ratio']==full['explained_variance_ratio']


def test_compact_coordinates_preserve_small_valid_geometry(lab_env):
    from app.records.vector_projection import project
    rid=recorded(lab_env,np.array([[1e-12,0.],[0.,2e-12],[-3e-12,1e-12]]))
    full=project(rid);compact=project(rid,compact=True)
    actual=np.array([point[:2] for point in compact['points']])
    expected=np.array([[point['x'],point['y']] for point in full['points']])
    assert compact['coordinate_significant_digits']==8 and np.any(actual!=0)
    np.testing.assert_allclose(actual,expected,rtol=1e-7,atol=0)


def test_preview_samples_evenly_and_preserves_original_row_numbers(lab_env, monkeypatch):
    from app.records import vector_projection as vp
    data = np.arange(66).reshape(22, 3)
    rid = recorded(lab_env, data, [{'vector_row': i, 'source_file': f'{i}.pdf', 'pdf_pages': [1]} for i in range(22)])
    monkeypatch.setattr(vp, 'MAX_ELEMENTS', 15)
    full = vp.project(rid, preview=True)
    compact = vp.project(rid, compact=True, preview=True)
    assert compact['row_indices'] == [0, 5, 10, 15, 21]
    assert compact['shape'] == [22, 3] and compact['included'] == 5
    assert compact['sampled'] and not compact['complete']
    for point, triple, index in zip(full['points'], compact['points'], compact['row_indices']):
        assert point['row'] == index and compact['sources'][triple[2]]['source_file'] == f'{index}.pdf'
    with pytest.raises(ValueError, match='22개'):
        vp.project(rid)


def test_fast_preview_projects_all_rows_onto_reproducible_principal_axes(lab_env):
    from app.records.vector_projection import project
    rng = np.random.default_rng(23)
    data = rng.standard_normal((128, 3)) @ rng.standard_normal((3, 70))
    rid = recorded(lab_env, data)
    preview = project(rid, preview=True)
    exact = project(rid)
    assert preview['complete'] and preview['approximate'] and not preview['sampled']
    np.testing.assert_allclose(preview['explained_variance_ratio'], exact['explained_variance_ratio'], atol=1e-8)


def test_preview_keeps_coordinates_when_only_the_metadata_exceeds_its_limit(lab_env, monkeypatch):
    from app.records import vector_projection as vp
    rid = recorded(lab_env, np.eye(3), [{"vector_row": 0, "source_file": "source.pdf"}])
    monkeypatch.setattr(vp, "MAX_METADATA_BYTES", 8)
    monkeypatch.setattr(vp, "MAX_DIMENSIONS", 2)
    result = vp.project(rid, preview=True)
    assert result["complete"] and not result["sampled"] and result["metadata_note"]
    assert result["included"] == 3 and not result["metadata_complete"]

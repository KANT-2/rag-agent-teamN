import json
from pathlib import Path
import subprocess


def test_glossary_routes_match_actual_pipeline_order():
    from app.pipeline.stages import WORKFLOW
    source = """
    const {buildSync}=require('esbuild');
    const built=buildSync({entryPoints:['frontend/lib/glossary.js'],bundle:true,platform:'node',format:'cjs',write:false});
    const loaded={exports:{}}; new Function('module','exports','require',built.outputFiles[0].text)(loaded,loaded.exports,require);
    const {WORKFLOW_KEYS,GLOSSARY,plain}=loaded.exports;
    console.log(JSON.stringify({order:WORKFLOW_KEYS,entries:GLOSSARY,names:['pdf_parsing','query_processing','dense_retrieval','llm_generation','citation_validation'].map(plain)}));
    """
    catalog = json.loads(subprocess.check_output(['node','-e',source],cwd=Path(__file__).resolve().parents[1],text=True))
    assert catalog['order'] == [stage.key for stage in WORKFLOW]
    assert catalog['names'] == ['문서 읽기','질문 다듬기','뜻으로 찾기','답 쓰기','근거 확인']
    assert len({entry['key'] for entry in catalog['entries']}) == len(catalog['entries'])
    for entry in catalog['entries']:
        assert all(entry.get(key) for key in ('key','plain','term','what','analogy','effect'))

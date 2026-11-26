"""Read a selected result's lineage and counts without loading vectors or generating text."""
from __future__ import annotations
import json
from sqlalchemy import select, func
from sqlalchemy.exc import NoResultFound
from app.storage import db
from app.storage.models import LabRun, WorkOutput, RagWork, IndexVersionRecord, Job
from app.storage.artifacts import read_json
from app.storage.index_records import index_is_visible
from app.config import baseline_config

STEPS={'pdf':'parse','chunking':'chunking','embedding':'embed','retrieval':'bm25'}
PARENT={'chunking':'pdf','embedding':'chunking','retrieval':'embedding'}

def setting_diff(a,b,path=''):
    if isinstance(a,dict) and isinstance(b,dict):
        return [change for key in sorted(set(a)|set(b)) for change in setting_diff(a.get(key),b.get(key),f'{path}.{key}'.strip('.'))]
    if isinstance(a,list) and isinstance(b,list):
        return [change for i in range(max(len(a),len(b))) for change in setting_diff(a[i] if i<len(a) else None,b[i] if i<len(b) else None,f'{path}.{i}'.strip('.'))]
    return [] if a==b else [{'path':path,'key':path.split('.')[-1],'a':a,'b':b}]


def _metadata(stage,kind,record_id,owner,trace_access=False):
    index=db.row(select(IndexVersionRecord).where(IndexVersionRecord.index_version==record_id))
    if index:
        if not trace_access and not index_is_visible(record_id,owner):raise NoResultFound('이 결과를 볼 수 없어요.')
        manifest=read_json(f'indexes/{record_id}/manifest.json') or {}
        vectors=sum(item.get('n',0) for item in manifest.get('indexes',{}).values())
        if stage=='chunking':
            from app.experiments.data_versions import _archive_paths
            config=index['pipeline'].get('chunking',{})
            parents=[{'stage':'pdf','kind':'archive','record_id':path} for path in _archive_paths(record_id)]
        else:
            config=next((item.get('embedder') for item in reversed(index['pipeline'].get('indexes',[])) if item.get('embedder')), {})
            parents=[{'stage':'chunking','kind':'index','record_id':record_id}]
            if index.get('work_id'):
                original=db.row(select(WorkOutput.inputs).where(WorkOutput.work_id==index['work_id'],WorkOutput.stage=='embed',WorkOutput.summary['index_version'].as_string()==record_id))
                chunk=(original or {}).get('inputs',{}).get('chunking')
                if chunk:parents=[{'stage':'chunking','kind':'work','record_id':chunk}]
        counts={'chunks':index['chunk_count']}
        if stage!='chunking':counts.update(vectors=vectors or (index['chunk_count'] if index['embedding_dim'] else 0),dimension=index['embedding_dim'])
        return {'stage':stage,'kind':kind,'record_id':record_id,'created_by':index['created_by'],'created_at':index['created_at'],
                'settings':index['pipeline'],'config':config,'documents':manifest.get('documents',[]),'parents':parents,'counts':counts}
    if kind=='version':
        row=db.row(select(LabRun.record_id,LabRun.inputs,LabRun.owner,LabRun.created_at,LabRun.purpose,func.json_extract(LabRun.payload,'$.documents').label('documents'))
                   .where(LabRun.record_id==record_id,LabRun.stage==stage))
        if not row:
            job=db.row(select(Job).where(Job.job_id==record_id,Job.kind=="data_version",Job.stage==stage))
            if not job:raise NoResultFound('이 결과를 볼 수 없어요.')
            return {'stage':stage,'kind':kind,'record_id':record_id,'created_by':job['owner'],'created_at':job['created_at'],'settings':{},'config':{},'documents':[],'parents':[],'counts':{}}
        inputs=row['inputs'] or {};settings=inputs.get('settings',{})
        documents=json.loads(row['documents']) if isinstance(row['documents'],str) else row['documents'] or []
        names=[item['source_file'] for item in documents if isinstance(item,dict) and item.get('source_file')]
        return {'stage':stage,'kind':kind,'record_id':record_id,'created_by':row['owner'],'created_at':row['created_at'],
                'settings':settings,'config':settings.get(STEPS.get(stage),settings),'documents':names or ([settings['filename']] if settings.get('filename') else []),
                'parents':inputs.get('parents',[]),'purpose':row.get('purpose') or inputs.get('purpose'),
                'counts':{key:inputs.get(source,settings.get(source)) for key,source in [('pages','page_count'),('chunks','chunk_count'),('vectors','vector_count'),('dimension','dimension'),('top_k','top_k')] if inputs.get(source,settings.get(source)) is not None}}
    if kind=='work':
        row=db.row(select(WorkOutput.stage.label("step"),WorkOutput.config,WorkOutput.inputs,WorkOutput.summary,WorkOutput.started_at,RagWork.owner,RagWork.source_file)
                   .join(RagWork,RagWork.work_id==WorkOutput.work_id).where(WorkOutput.attempt_id==record_id,WorkOutput.stage.in_(['dense','bm25','fusion','rerank'] if stage=='retrieval' else [STEPS[stage]])))
        if row:
            summary=row['summary'] or {};inputs=row['inputs'] or {};docs=summary.get('documents') or {}
            parent_stage=('chunking' if row['step']=='bm25' else 'embedding') if stage=='retrieval' else PARENT.get(stage);key=STEPS.get(parent_stage);parent=inputs.get(key) if key else None
            counts={key:summary[source] for key,source in [('pages','pages'),('chunks','chunks'),('dimension','vector_dimension')] if summary.get(source) is not None}
            if stage=='embedding':
                manifest=read_json(f"indexes/{summary['index_version']}/manifest.json") if summary.get('index_version') else {}
                counts['vectors']=sum(item.get('n',0) for item in (manifest or {}).get('indexes',{}).values()) or summary.get('chunks',0)
            if stage=='retrieval':counts['top_k']=(row['config'].get('step') or {}).get('params',{}).get('top_k') or summary.get('hits')
            return {'stage':stage,'kind':kind,'record_id':record_id,'created_by':row['owner'],'created_at':row['started_at'],'settings':row['config'],'config':row['config'],
                    'documents':list(docs) if isinstance(docs,dict) else docs or [row['source_file']],
                    'parents':[{'stage':parent_stage,'kind':'work','record_id':parent}] if isinstance(parent,str) else [],
                    'counts':counts}
    if kind=='archive' and stage=='retrieval':
        from app.experiments.search_catalog import catalog_records
        row=next((row for row in catalog_records(owner) if row['record_id']==record_id and row['kind']=='archive'),None)
        if row:
            source=row.get('source');parents=[{**source,'stage':'embedding' if source.get('stage')=='index' else source.get('stage')}] if source else []
            return {**row,'stage':stage,'kind':kind,'documents':row.get('documents',[]),'parents':parents,
                    'settings':{},'config':{},'counts':{'top_k':row.get('top_k')}}
    if kind=='archive' and stage=='pdf':
        from app.experiments.pdf_catalog import catalog_records
        row=next((row for row in catalog_records(owner) if row['record_id']==record_id and row['kind']=='archive'),None)
        if row:return {**row,'stage':stage,'kind':kind,'documents':[row['filename']],'parents':[],'settings':{'parse':row.get('parse')},'config':row.get('parse') or {},'counts':{'pages':row.get('page_count')}}
    raise NoResultFound('이 결과를 볼 수 없어요.')


def journey(stage,kind,record_id,owner,*,trace_id=None):
    if stage=='retrieval' and kind=='preview':kind='version'
    trace=None
    if trace_id:
        from app.learning.traces import view
        trace=view(trace_id,owner)
        record_id=trace['index_version'];kind='index';stage='embedding'
        if not record_id:return {'counts':{},'documents':[],'lineage':[]}
    if stage not in STEPS:raise ValueError('문서 읽기, 조각, 검색용 변환, 찾아보기 중에서 골라 주세요.')
    nodes=[];seen=set()
    def visit(s,k,r,depth=0):
        key=(s,k,r)
        if key in seen or depth>8:return
        seen.add(key)
        node=_metadata(s,k,r,owner,bool(trace));nodes.append(node)
        for parent in node.get('parents',[])[:20]:
            try:visit(parent.get('stage') or PARENT.get(s,'pdf'),parent['kind'],parent['record_id'],depth+1)
            except NoResultFound:continue  # Do not expose an inaccessible parent's metadata.
    visit(stage,kind,record_id)
    counts={};documents=[]
    for node in reversed(nodes):
        counts.update({k:v for k,v in node['counts'].items() if v is not None})
        documents.extend(name for name in node['documents'] if name not in documents)
    pdf_nodes=[node for node in nodes if node['stage']=='pdf' and node['counts'].get('pages') is not None]
    if pdf_nodes:counts['pages']=sum(node['counts']['pages'] for node in pdf_nodes)
    if documents and counts.get('pages') is None:
        from app.pipeline.document_catalog import document_info
        from app.pipeline.offline import require_pdf
        pages=[]
        for name in documents:
            try:pages.append(document_info(require_pdf(name))['page_count'])
            except (FileNotFoundError,NoResultFound,ValueError):pass
        if len(pages)==len(documents) and all(page is not None for page in pages):counts['pages']=sum(pages)
    if trace and trace.get('config'):
        config=trace['config'];counts['top_k']=config.get('retrieval',[{}])[-1].get('top_k')
        manifest=read_json(f"indexes/{trace['index_version']}/manifest.json") or {}
        embedded=manifest.get('indexes',{})
        names={retriever.get('params',{}).get('index') for step in config.get('retrieval',[]) for retriever in step.get('retrievers',[]) if retriever.get('op')=='dense'}-{None}
        used=[item for name,item in embedded.items() if not names or name in names]
        if used:counts['vectors']=sum(item.get('n',0) for item in used)
    count_note=''
    if counts.get('chunks') is not None and counts.get('vectors') is not None and counts['chunks']!=counts['vectors']:
        if counts['chunks']>counts['vectors']:
            count_note=f"이 색인의 전체 조각 {counts['chunks']:,}개 중 선택한 검색 단위의 {counts['vectors']:,}개를 숫자로 바꿨어요. 나머지 단위의 조각도 함께 보관해요."
        else:count_note='같은 조각을 여러 검색 색인에서 변환해서 숫자 묶음 수가 전체 조각 수보다 많아요.'
    baseline=baseline_config().model_dump();key=STEPS[stage]
    default=baseline['indexes'][-1].get('embedder',{}) if stage=='embedding' else {'top_k':baseline['retrieval'][-1]['top_k']} if stage=='retrieval' else baseline.get(key,{})
    current=nodes[0]
    input_config=next((node.get('settings',{}).get(key) for node in nodes[1:] if node.get('settings',{}).get(key)),None)
    if stage=='embedding':
        input_config=next((node.get('settings',{}).get('indexes',[{}])[-1].get('embedder') for node in nodes[1:] if node.get('settings',{}).get('indexes')),None)
    basis='입력 결과의 설정' if input_config else '입력에 같은 단계 설정이 없어 팀 기본 설정'
    return {'available':True,'count_note':count_note,'counts':{**counts,'docs':len(documents)},'documents':documents,'lineage':list(reversed(nodes)),
            'comparison_basis':basis,'current':current,'changes':setting_diff(input_config or default,current.get('config',{}))[:40]}

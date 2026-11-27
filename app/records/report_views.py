"""Human-facing projections of committed analysis artifacts; never infer a successful server replay."""
from __future__ import annotations
from typing import Any
GROUPS={'general':'일반 개발','reason_dev':'추론 개발','reason_holdout':'추론 최종 확인','general_holdout':'일반 최종 확인','official':'공식 문항','all':'전체','heldout':'최종 확인 전체','fixed30':'고정 30문항'}


def comparison_row(key: str, value: dict) -> dict:
    before, after=value.get('previous',{}),value.get('new',{})
    return {'group':GROUPS.get(key,key),'questions':value.get('n'), 'scorable':value.get('scorable'),
        'before_complete':before.get('complete'),'after_complete':after.get('complete'),
        'gains':value.get('gains'),'losses':value.get('losses'),
        'before_tokens':before.get('prompt_tokens'),'after_tokens':after.get('prompt_tokens')}


def verification(value: dict) -> dict:
    commit=value.get('commit') or value.get('branch_replay') or {}
    if not isinstance(commit,dict):commit={}
    chunks=value.get('physical_chunk_rebuild') or value.get('retained_source_checks') or {}
    work=value.get('normal_workbench') or {}
    fields={'final source IDs':'최종 근거 ID','complete native ContextRecord hash':'최종 근거 내용','full prompt hash':'전체 프롬프트',
            'labels hash':'정답 라벨','prompt input tokens':'프롬프트 입력 토큰','all source evidence atoms':'필수 근거 단위'}
    return {'commit':commit.get('verified_commit') or value.get('verified_commit'), 'questions':commit.get('questions'),
        'checks':[fields.get(field,field) for field in commit.get('verified_fields',[])],
        'chunks':chunks.get('count'),'all_chunk_fields':chunks.get('compared_all_fields'),
        'question':work.get('question'),'question_id':work.get('question_id'),
        'context_prompt_equal':work.get('native_transformer_context_and_prompt_equal')}


def project(path: str, data: Any) -> dict:
    if isinstance(data,dict) and isinstance(data.get('all'),dict) and 'previous' in data['all'] and 'new' in data['all']:
        rows=[comparison_row('all',data['all'])]
        rows.extend(comparison_row(key,v) for key,v in data.get('groups',{}).items() if isinstance(v,dict))
        scenarios=data.get('dev_30_token_scenarios',{})
        tokens=[]
        for key,before in scenarios.get('previous',{}).items():
            after=scenarios.get('new',{}).get(key,{})
            tokens.append({'scenario':key,'before_p95':before.get('p95'),'after_p95':after.get('p95'),
                          'before_over':before.get('over_100k'),'after_over':after.get('over_100k'), 'batches':after.get('batches')})
        return {'kind':'paired_summary','comparison':rows,'tokens':tokens,'verification':verification(data),
                'measurement':data.get('measurement'),'new_api_calls':sum(data.get(key,0) for key in ('new_generation_calls','new_judge_calls','new_embedding_calls'))}
    if isinstance(data,dict) and isinstance(data.get('config'),dict) and ('parse' in data['config'] or 'retrieval' in data['config']):
        return {'kind':'configuration','config':data['config'],'selection':data.get('selection',{})}
    if isinstance(data,dict) and ('physical_chunk_rebuild' in data or ('commit' in data and 'normal_workbench' in data)):
        return {'kind':'verification','verification':verification(data)}
    if isinstance(data,dict) and isinstance(data.get('results'),list) and isinstance(data.get('summary'),dict):
        return {'kind':'evaluation','metrics':data['summary'],'questions':len(data['results'])}
    return {'kind':'generic','data':data}


def label(path: str) -> str:
    name=path.rsplit('/',1)[-1]
    names={'paired_report.json':'근거 충족도 비교','configuration.json':'실행 설정과 선택 근거',
        'feature_branch_reproduction.json':'커밋 기반 재현 대조','paired_source_and_prompt_590.jsonl':'문항별 근거·토큰 비교',
        'results.json':'전체 평가 결과','completed_summary.json':'완료 요약','final_comparison.json':'최종 비교',
        'report.json':'분석 보고서','plan.json':'실험 계획','reproduction.json':'재현 검증'}
    return names.get(name,name.rsplit('.',1)[0].replace('_',' '))

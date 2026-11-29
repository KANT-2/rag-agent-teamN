"""Human-facing projections of committed analysis artifacts; never infer a successful server replay."""
from __future__ import annotations
import json
from functools import lru_cache
from typing import Any

from app.records import store
from app.records.files import iter_jsonl
from app.records.paging import selected_rows
from pathlib import Path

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


def _pipeline_field(value):
    if isinstance(value, dict) and any(isinstance(value.get(key), dict) and value[key].get("op")
                                       for key in ("parse", "context", "prompt", "generation")):
        return {"pipeline_config": value}
    return {}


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
    return {'kind':'generic','data':data, **_pipeline_field(data)}


def label(path: str) -> str:
    name=path.rsplit('/',1)[-1]
    names={'paired_report.json':'근거 충족도 비교','configuration.json':'실행 설정과 선택 근거',
        'feature_branch_reproduction.json':'커밋 기반 재현 대조','paired_source_and_prompt_590.jsonl':'문항별 근거·토큰 비교',
        'results.json':'전체 평가 결과','completed_summary.json':'완료 요약','final_comparison.json':'최종 비교',
        'report.json':'분석 보고서','plan.json':'실험 계획','reproduction.json':'재현 검증'}
    return names.get(name,name.rsplit('.',1)[0].replace('_',' '))

# Presentation names describe stored fields; values and conclusions always come from the committed source.
METRIC_NAMES = {
 'n':'대상 문항','n_cases':'대상 문항','n_questions':'대상 문항','questions':'대상 문항',
 'official_distinct_questions':'서로 다른 제출 질문','scorable':'근거 평가 가능 문항','full_evidence_n':'필수 근거 충족 문항',
 'completed_native_comparisons':'저장된 비교 실행','modeled_30_tokens':'30문항 예상 토큰','projected_fixed_30_tokens':'고정 30문항 예상 토큰',
 'hybrid_evidence':'결합 순위의 근거 충족 문항','hybrid_fixed30':'결합 순위의 30문항 예상 토큰',
 'cost':'추가 비용','new_api_cost':'신규 API 비용','new_api_calls':'신규 API 요청','new_provider_calls':'신규 제공자 API 요청','new_paid_tokens':'신규 유료 토큰',
 'n_historical_answers':'재사용 가능한 과거 답변','n_requested_answers':'답변 확인 대상','n_source_correct_on_available':'확인 가능한 답변 중 원문 판정 정답',
 'general_development_complete':'일반 개발 근거 충족','general_holdout_complete':'일반 최종 확인 근거 충족',
 'fixed_30_input_tokens':'고정 30문항 입력 토큰','official_30_input_tokens':'공식 30문항 입력 토큰','paired_row_input_delta':'비교 행의 입력 토큰 증가',
 'reasoning_ranked_then_omitted':'검색 후 빠진 추론 근거','restored_audited_source_fields':'복구한 원문 근거 항목',
 'budget_wrong_despite_full_evidence':'근거가 있어도 오답인 사례','non_check_calls':'검사용을 제외한 요청','non_check_distinct':'검사용을 제외한 질문',
 'search_replays_questions':'검색 재실행 질문','selected_general_all_evidence':'선택 설정의 일반 근거 충족','selected_reasoning_all_evidence':'선택 설정의 추론 근거 충족',
 'stored_submission_calls':'저장된 제출 요청','strict_anchor_missing_pages_case_count':'엄격한 원문 대조에서 불일치한 문항','strict_anchor_missing_units':'엄격한 원문 대조의 불일치 근거 단위','verified_glyph_both_native_and_index':'원문·인덱스에서 확인한 기호 단위',
 'pages':'처리한 PDF 페이지','affected_pages':'교정된 페이지','dense_after':'교정 후 벡터 검색 적중','dense_before':'교정 전 벡터 검색 적중',
 'direct_complete_after':'교정 후 필수 근거 충족','direct_complete_before':'교정 전 필수 근거 충족','reasoning_complete_after':'교정 후 추론 근거 충족','reasoning_complete_before':'교정 전 추론 근거 충족',
 'recent_pages_after':'교정 후 제출 질문의 페이지 충족','recent_pages_before':'교정 전 제출 질문의 페이지 충족',
 'leaf_chunks':'검색 청크','searchable_chunks':'검색 청크','protected_table_rows':'보존한 표 행','preserved_table_rows':'보존한 표 행',
 'hanging_joins':'들여쓰기 줄 연결','pdf_cell_joins':'표 셀 줄 연결','repeat_joins':'반복 연결','generation_calls':'답변 생성 요청',
 'wire_answered':'실제 응답한 문항','wire_abstained':'답변을 보류한 문항','answerable_part_while_abstained':'답변할 부분이 있는데 보류한 문항',
 'numeric_abstentions_supported':'수치 근거 부족으로 타당한 보류','partial_non_abstained':'일부만 응답한 문항','substantive_answers_matching_main_conclusion':'핵심 결론이 일치한 응답',
 'examined_missing_facts':'확인한 누락 사실','in_dense_or_bm25':'검색 후보에 있던 근거','in_selected_parent':'선택한 상위 청크에 있던 근거','in_final_excerpt':'최종 발췌에 남은 근거',
 'generation_input':'답변 생성 입력 토큰','generation_output':'답변 생성 출력 토큰','generation_total':'답변 생성 전체 토큰','first_batch_total':'첫 요청 묶음 전체 토큰',
 'with_eligible_citations_before_abstention':'보류 전 유효 출처가 있던 문항','control_no_parent_all_pages':'상위 청크 없이 필요한 페이지 충족','control_no_parent_facts':'상위 청크 없이 필수 사실 충족','control_original_all_pages':'기존 방식의 필요한 페이지 충족',
 'original_total_prompt_chars':'기존 프롬프트 문자 수','no_parent_total_prompt_chars':'상위 청크 없는 프롬프트 문자 수',
 'corrected_line_boundaries':'교정한 줄 경계','dense_page_hits_after':'교정 후 벡터 검색 페이지 적중','dense_page_hits_before':'교정 전 벡터 검색 페이지 적중',
 'median_vector_cosine':'변경 전후 벡터 유사도 중앙값','paired_retrieval_cases':'전후 검색 비교 문항',
 'complete_evidence':'필수 근거 충족','context_complete_pages':'최종 문맥의 필요 페이지 충족','dense_5_hit':'Hit@5 · 벡터 검색','bm25_5_hit':'Hit@5 · 키워드 검색','hybrid_5_hit':'Hit@5 · 결합 검색',
 'input':'입력 토큰','complete':'필수 근거 충족','prompt_tokens':'프롬프트 입력 토큰','full':'필수 근거 충족',
}
METRIC_NAMES.update({'all':'전체','groups':'문항 집단','cohorts':'문항 집단','before':'이전','after':'이후','previous':'이전','new':'새 설정','status':'진행 상태','questions':'대상 문항','reference_eligible':'근거 평가 가능 문항','cases_with_known_source_chunk_boundary_problem':'청킹 경계 문제가 확인된 문항','ce_model':'재정렬 모델','preselected_layout':'미리 정한 청크 구조','layout_selection':'청크 구조 선택 결과','grouping_inputs':'근거 묶음 입력','evidence_and_budget':'근거 충족과 토큰 예산','physical_coverage':'원문 근거 존재 범위','previous_search_baseline':'기존 검색 기준','official_submission_action':'공식 제출 변경','new_generated_answers':'새로 생성한 답변','accounting':'측정 방법','settings':'실행 설정','selection':'선택 기준','winner':'선택한 설정','eligible':'비교 기준 충족','development':'개발 질문셋 결과','independent':'독립 확인 결과','panels':'고정 질문 묶음','combined':'전체 결과','held_out':'최종 확인 결과','fixed30':'고정 30문항','source_verification':'원문 근거 검증','actual_generated_accuracy':'실제 생성 답변 정답률','generated_answer_accuracy':'생성 답변 정답률','official_grading_per_item':'문항별 공식 점수','retained_source_checks':'보존한 원문 검증','branch_replay':'커밋의 실행 대조','preprocessing_and_index':'문서 처리와 인덱스','checks':'확인 항목','billed_tokens':'실제 청구 토큰','normal_workbench':'일반 실행의 결과','source_range_examples':'원문 범위 예시','final_answer_cohorts':'문항 집단별 답변 확인','token_budget':'토큰 예산','source_fields':'원문 근거 항목','development_choice':'개발 단계 선택','secondary_choice':'추가 선택','retrieval_evidence':'검색 근거 충족','input_budget':'입력 토큰 예산','source_regression':'원문 근거 회귀 확인','offline_reasoning':'추론 근거 분석','final_native_validation':'최종 파이프라인 검증','history_source_grades':'과거 응답의 원문 판정','controlled_search_evidence':'검색 방식별 근거 충족','controlled_search_arms':'비교한 검색 방식','stored_graded_generation_460':'과거 저장 답변의 판정','stage_names':'단계별 누락 원인 이름','source_anchor_interpretation':'원문 대조 기준 해석','actual_compute':'실제 계산 사용량','backend_equivalence':'계산 방식 간 결과 대조','holdout_changes':'최종 확인 집단의 변화','generation_cohorts':'문항 집단별 답변 생성','search_groups':'문항 집단별 검색 결과','source_reviews_by_anchor_completeness':'근거 충족에 따른 원문 검토','verified':'검증 결과','scope':'분석 범위','method':'측정 방법','reason':'기록된 이유','rule':'적용 규칙','choice':'선택한 설정','constraints':'제약 조건','decision':'기록된 판단','summary':'요약','text':'본문','question':'질문','q':'질문','wire_answer':'실제 반환 답변','draft':'생성 초안','source_verdict':'원문 검토 판정','source_references':'원문 출처','cause':'기록된 원인','detail':'상세 관찰','source_fact':'원문 사실','validation':'검증 결과','usage':'사용량','context_control':'문맥 대조','arms':'비교 설정','records':'문항별 기록','source_review':'원문 검토'})

MATERIAL_LABELS = {
 'completed_chunk_boundary_study':'청킹 경계 실험의 완료 요약','completed_report':'실험 완료 요약','completed_study':'실험 완료 요약',
 'nested_base_paired_report':'계층형 묶음 · 기존 순위 비교','nested_ce_paired_report':'계층형 묶음 · 재정렬 비교',
 'retained_base_paired_report':'오버랩 보존 · 기존 순위 비교','retained_ce_paired_report':'오버랩 보존 · 재정렬 비교',
 'wide_rerank_paired_report':'넓은 후보 재정렬 비교','retained_source_coverage_summary':'오버랩 보존 후 원문 근거 범위','source_coverage_summary':'원문 근거 범위 요약',
 'all_four_comparisons_590':'네 가지 설정의 문항별 비교','boundary_diagnosis_49':'청킹 경계 누락 진단','chosen_before_validation':'최종 확인 전 선택한 설정',
 'normal_workbench_proof':'일반 실행과 입출력 대조','retained_normal_workbench_proof':'오버랩 보존 실행과 입출력 대조',
 'physical_availability_590':'문항별 원문 근거 존재 확인','retained_physical_availability_590':'오버랩 보존 후 문항별 원문 근거',
 'per_page_structure':'페이지별 청크 구조','retained_per_page_structure':'오버랩 보존 후 페이지별 청크 구조',
 'retained_development_decision':'오버랩 보존 설정의 개발 판단','materialized_work_and_index':'실행 설정과 인덱스','retained_materialized_work_and_index':'오버랩 보존 실행 설정과 인덱스',
 'method_snapshot':'재정렬 모델과 구현 기준','frozen':'고정한 개발 설정','protocol':'실험 절차','comparison_protocol':'비교 기준과 절차',
 'dense_bm25_fused_590':'문항별 벡터·키워드·결합 검색','development_freeze':'개발 단계에서 고정한 선택','native_model_verification':'원래 모델과 계산 결과 대조',
 'intermediate_recall':'중간 후보의 근거 회수','three_depths_104':'후보 수 세 가지의 문항별 비교','verified_local_model_logits':'문항별 재정렬 점수',
 'index_validation':'인덱스 구성 확인','native_configuration':'실행에 사용한 설정','verified_overlaps':'원문과 대조한 겹침 구간','serving_verification':'서버 제공 결과 대조',
 'source_version':'비교 기준의 원본 버전','initial_capacity':'기존 문맥의 근거 수와 토큰','row_trial':'표 행 복원 결과','row_trial_590':'문항별 표 행 복원 비교',
 'answer_replay_150':'문항별 과거 답변 재사용 판정','paired_answers':'문항별 전후 답변','paired_answers_50':'문항별 전후 답변','paired_contexts_590':'문항별 설정에 따른 근거',
 'paired_context_evidence_590':'문항별 근거 충족 비교','reasoning_boundaries_60':'추론 문항별 근거 누락 단계','reasoning_boundaries':'추론 근거 누락 단계 요약',
 'source_review_150':'문항별 답변과 원문 검토','history_150':'제출 질문별 과거 응답과 판정','official_responses':'공식 제출 질문별 응답과 원문 검토',
 'paired_search_490':'문항별 검색 방식 비교','golden_460':'골든 문항별 저장된 평가와 누락 단계','search_candidates_490':'문항별 검색 후보',
 'paired_retrieval':'문항별 교정 전후 검색','page_review':'페이지별 원문 교정 검토','native_geometry':'PDF 좌표와 줄 교정','line_geometry_audit':'원문 줄 좌표 검토',
 'paired_metrics':'교정 전후 검색 지표','summary':'분석 결과 요약','result_summary':'분석 결과 요약','completed_summary':'실험 완료 요약',
 'final_comparison':'최종 비교 결과','plan':'실험 계획','predeclared_plan':'미리 정한 비교 계획','provenance':'자료의 출처와 대조 기준',
 'source_integrity':'원문 보존 검증','input_document_integrity':'입력 문서 보존 검증','activated_snapshot':'당시 제공 중인 설정',
 'source_predicates':'문항별 원문 판정 기준','source_reflow_tool':'줄 교정 도구 코드','study_scripts':'실험에 사용한 코드','study_script':'실험에 사용한 코드','tool':'교정 도구 코드',
 'reproduction':'재현에 사용한 코드와 자료','test_outcomes':'테스트 결과','tests':'테스트 결과','decision':'개발 설정 선택 결과',
}
SECTIONS={'results':'요약·비교','questions':'문항·답변','documents':'문서·청크','settings':'설정·계획','verification':'검증·출처','code':'실행 코드'}

def metric_name(key):
    return METRIC_NAMES.get(key,key.replace('_',' '))

def material_label(path):
    name=path.rsplit('/',1)[-1].rsplit('.',1)[0]
    if name in MATERIAL_LABELS:return MATERIAL_LABELS[name]
    words={'adaptive':'적응형','eighth':'추가 근거','source':'원문','scores':'점수','score':'점수','plan':'계획','protocol':'절차','refill':'결과 재충원','registered':'사전 등록','overlap':'겹침','preservation':'보존','frozen':'고정','development':'개발','retained':'오버랩 보존','decision':'선택 결과','reproduction':'재현','commit':'코드 버전','proof':'대조','paired':'전후','metrics':'지표','summary':'요약','index':'인덱스','validation':'검증','rank':'순위','budget':'예산','compact':'간결한 근거','probe':'예비 확인','screening':'사전 비교','freeze':'고정','prompt':'프롬프트','configuration':'설정','work':'실행','creation':'생성','reusable':'재사용','verification':'검증','capacity':'수용량','initial':'초기','final':'최종','comparison':'비교','answers':'답변','contexts':'문맥','rows':'행','field':'항목','fields':'항목','search':'검색','tests':'테스트','outcomes':'결과','audit':'검토','query':'질문','vector':'벡터','provenance':'출처','candidate':'후보','candidates':'후보','retrieval':'검색','boundary':'경계','boundaries':'경계','reasoning':'추론','script':'실행 코드','scripts':'실행 코드','economy':'토큰 절감','results':'결과','next':'다음','dev':'개발','link':'참조','slice':'발췌','dry':'실행 전','order':'순서','pilot':'예비','named':'이름으로 찾은','reference':'참조','postselection':'선택 후','table':'표','examples':'예시','baseline':'비교 기준','excerpt':'발췌','operator':'연산자','native':'기존 실행','model':'모델','logits':'원시 점수','local':'로컬','three':'세 가지','depths':'후보 수','intermediate':'중간','recall':'회수','source verified':'원문 확인','eight':'8개','glyph':'기호','anchor':'근거 기준','equivalence':'동등성','replay':'실행 대조','input':'입력','document':'문서','integrity':'보존','geometry':'좌표','activated':'당시 활성','snapshot':'스냅샷','zero':'추가 요청 없음','cost':'비용','policy':'정책','routes':'경로','concurrent':'동시 실행','tie':'동점','test':'테스트'}
    return ' '.join(words.get(word,word) for word in name.replace('-','_').split('_'))

def material_category(path):
    name=path.rsplit('/',1)[-1].lower()
    if any(token in name for token in ('script','tool','operator')):return 'code'
    if path.endswith(('.jsonl','.csv')) and not any(token in name for token in ('page','geometry','overlap')):return 'questions'
    if any(token in name for token in ('page','geometry','structure','overlap','coverage','capacity')) and not any(token in name for token in ('plan','protocol','report')):return 'documents'
    if any(token in name for token in ('verification','proof','provenance','integrity','test','reproduction','commit','audit','source_predicate')):return 'verification'
    if any(token in name for token in ('plan','protocol','freeze','frozen','decision','config','snapshot','version','creation')):return 'settings'
    return 'results'

def _unit(key):
    if 'token' in key or key in {'generation_input','generation_output','generation_total','first_batch_total'}:return '토큰'
    if 'cost' in key:return 'USD'
    if key=='median_vector_cosine':return ''
    if 'page' in key:return '쪽'
    if 'chunk' in key:return '개'
    if 'rows' in key:return '행'
    if 'chars' in key:return '자'
    if 'boundaries' in key:return '곳'
    if 'calls' in key or 'requests' in key or key=='completed_native_comparisons':return '회'
    if key in {'n','full_evidence_n'} or any(k in key for k in ('cases','questions','complete','answers','answered','abstained','distinct')):return '문항'
    return '건'

def _study_overview(record, read):
    manifest=record['manifest'];files=manifest['files'];metrics=manifest.get('metrics') or record.get('metrics') or {}
    measurements=[{'key':key,'label':metric_name(key),'value':value,'unit':_unit(key),'denominator':metrics.get('n_historical_answers') if key=='n_source_correct_on_available' else metrics.get('scorable') if key=='full_evidence_n' else None} for key,value in metrics.items() if isinstance(value,(int,float)) and not isinstance(value,bool)]
    priority=['n_questions','n_cases','n','official_distinct_questions','full_evidence_n','hybrid_evidence','direct_complete_after','n_source_correct_on_available','wire_abstained','modeled_30_tokens','projected_fixed_30_tokens','fixed_30_input_tokens','generation_total','new_api_calls','new_provider_calls','new_api_cost','cost']
    order={key:i for i,key in enumerate(priority)};highlights=sorted(measurements,key=lambda m:order.get(m['key'],len(order)+measurements.index(m)))[:4]
    comparisons=[];limits=[];facts=[];primary=None
    for path in files:
        name=path.rsplit('/',1)[-1]
        if not path.startswith('files/') or not path.endswith('.json') or files[path]['bytes']>250000:continue
        if not any(word in name for word in ('summary','completed','report','paired_metrics','provenance','integrity')):continue
        data=read(path)
        if not isinstance(data,dict):continue
        if primary is None or ('completed' in name or 'result_summary' in name):primary=path
        # Known paired schemas preserve the actual denominator and measure name.
        overall=data.get('all') or data.get('combined') or {}
        if isinstance(overall,dict):
            for candidate,title in [('hybrid','기존 순위와 재정렬 결합'),('pure','재정렬 단독'),('candidate','후보 설정')]:
                before=overall.get('original',{});after=overall.get(candidate,{})
                if isinstance(before,dict) and isinstance(after,dict) and isinstance(before.get('complete'),(int,float)) and isinstance(after.get('complete'),(int,float)):
                    comparisons.append({'label':title+' · 필수 근거 충족','before':before['complete'],'after':after['complete'],'source':path,'unit':'문항','n':overall.get('scorable') or after.get('eligible')})
            before,after=overall.get('baseline_evidence',{}),overall.get('candidate_evidence',{})
            if isinstance(before,dict) and isinstance(after,dict) and 'complete' in before and 'complete' in after:
                comparisons.append({'label':'기존 문맥과 겹침 보존 · 필수 근거 충족','before':before['complete'],'after':after['complete'],'source':path,'unit':'문항','n':after.get('eligible')})
        for group,value in (data.get('generation_cohorts') or {}).items():
            if not isinstance(value,dict):continue
            before,after=value.get('frozen',{}),value.get('revalidated',{})
            if 'judged_correct' in before and 'judged_correct' in after:
                comparisons.append({'label':f"{GROUPS.get(group,group)} · 답변 재검증 전후 정답 판정",'before':before['judged_correct'],'after':after['judged_correct'],'source':path,'unit':'문항','n':after.get('n')})
        selected_arm=data.get('selected_arm')
        for group,value in (data.get('controlled_search_evidence') or {}).items():
            if not isinstance(value,dict):continue
            arms=value.get('arms') or {};before=arms.get('submitted',{});after=arms.get(selected_arm,{})
            if 'complete' in before and 'complete' in after:
                comparisons.append({'label':f"{GROUPS.get(group,group)} · 제출 당시와 선택 검색의 근거 충족",'before':before['complete'],'after':after['complete'],'source':path,'unit':'문항','n':value.get('unit_evaluable')})
        paired=data.get('all')
        if isinstance(paired,dict) and isinstance(paired.get('previous'),dict) and isinstance(paired.get('new'),dict):
            before,after=paired['previous'].get('complete'),paired['new'].get('complete')
            if isinstance(before,(int,float)) and isinstance(after,(int,float)):
                comparisons.append({'label':material_label(path)+' · 필수 근거 충족','before':before,'after':after,'source':path,'unit':'문항','n':paired.get('scorable')})
        for key,value in data.items():
            if key.endswith('_before') and isinstance(value,(int,float)) and isinstance(data.get(key[:-7]+'_after'),(int,float)):
                comparisons.append({'label':metric_name(key).replace('교정 전 ','').replace('변경 전 ',''),'before':value,'after':data[key[:-7]+'_after'],'source':path,'unit':_unit(key)})
        cohorts=data.get('cohorts') or data.get('groups') or data.get('retrieval_evidence') or {}
        if isinstance(cohorts,dict):
            for group,value in cohorts.items():
                if not isinstance(value,dict):continue
                if isinstance(value.get('previous_correct'),(int,float)) and isinstance(value.get('correct'),(int,float)):
                    comparisons.append({'label':f"{GROUPS.get(group,group)} · 저장된 답변의 정답 판정",'before':value['previous_correct'],'after':value['correct'],'source':path,'unit':'문항','n':value.get('n')})
                pair=value.get('complete')
                if isinstance(pair,list) and len(pair)==2 and all(isinstance(v,(int,float)) for v in pair):
                    comparisons.append({'label':f'{GROUPS.get(group,group)} · 필수 근거 충족','before':pair[0],'after':pair[1],'source':path,'unit':'문항','n':value.get('scored') or value.get('n')})
                before,after=value.get('before'),value.get('after')
                if isinstance(before,dict) and isinstance(after,dict):
                    for metric in ('complete_evidence','context_complete_pages'):
                        if isinstance(before.get(metric),(int,float)) and isinstance(after.get(metric),(int,float)):
                            comparisons.append({'label':f'{GROUPS.get(group,group)} · {metric_name(metric)}','before':before[metric],'after':after[metric],'source':path,'unit':'문항','n':after.get('n')})
        if data.get('known_row_recovered') is True and '기록된 원문 행 복구 검증을 통과했습니다.' not in facts:facts.append('기록된 원문 행 복구 검증을 통과했습니다.')
        for key in ('generated_answer_accuracy','actual_generated_accuracy','official_grading_per_item','official_item_scores_available','official_case_labels_provided','portal_labels_provided'):
            value=data.get(key,'__absent__')
            if value is False or value is None or isinstance(value,str) and any(t in value.lower() for t in ('not measured','not available','unmeasured')):
                text='문항별 공식 점수는 이 자료에서 제공되지 않았습니다.' if any(t in key for t in ('official','portal')) else '새 설정의 생성 답변 정답률은 측정되지 않았습니다.'
                if text not in limits:limits.append(text)
        for key in ('new_generation_calls','new_embedding_calls','new_judge_calls','new_provider_calls','generated_model_requests','embedding_requests','judge_requests'):
            if data.get(key) == 0:
                labels={'new_generation_calls':'답변 생성','new_embedding_calls':'임베딩','new_judge_calls':'자동 채점','new_provider_calls':'제공자 API','generated_model_requests':'답변 생성','embedding_requests':'임베딩','judge_requests':'자동 채점'}
                text=f"이 자료에 기록된 신규 {labels[key]} 요청은 0회입니다."
                if text not in facts:facts.append(text)
        for key in ('limit','limitations','grading','selection_scope','source_pages_policy','eligibility','measurement'):
            value=data.get(key)
            if isinstance(value,str) and value.strip():limits.append({'label':{'limit':'분석 범위의 한계','limitations':'한계','grading':'판정 방법','selection_scope':'설정 선택 범위','source_pages_policy':'원문 페이지 대조 기준','eligibility':'비교 대상 기준','measurement':'측정 방법'}[key],'text':value,'source':path})
    unique=[];seen=set()
    for row in comparisons:
        signature=(row['label'],row['before'],row['after'])
        if signature not in seen:seen.add(signature);unique.append(row)
    return {'kind':'study_overview','highlights':highlights,'measurements':measurements,'comparisons':unique,
            'limits':limits,'facts':facts,'primary_path':primary,'file_count':sum(path.startswith('files/') for path in files)}


def object_view(data,node,offset,limit,query=""):
    parts=json.loads(node) if node else []
    if not isinstance(parts,list) or len(parts)>24 or not all(isinstance(p,(str,int)) and not isinstance(p,bool) for p in parts):raise ValueError('분석 항목 경로가 올바르지 않습니다.')
    value=data
    for part in parts:
        if isinstance(value,dict) and isinstance(part,str) and part in value:value=value[part]
        elif isinstance(value,list) and isinstance(part,int) and 0<=part<len(value):value=value[part]
        else:raise ValueError('저장된 분석 자료에 해당 항목이 없습니다.')
    if isinstance(value,list):
        matching=[item for item in value if not query or query.casefold() in json.dumps(item,ensure_ascii=False).casefold()]
        return {'kind':'material_array','items':matching[offset:offset+limit],'total':len(matching),'offset':offset,'node':parts}
    if not isinstance(value,dict):return {'kind':'material_scalar','value':value,'node':parts}
    entries=[]
    for key,item in value.items():
        complex=isinstance(item,(dict,list));long_text=isinstance(item,str) and len(item)>1600;entries.append({'key':key,'label':metric_name(key),'type':'array' if isinstance(item,list) else 'object' if isinstance(item,dict) else 'text' if long_text else 'value','count':len(item) if complex or long_text else None,'value':None if complex or long_text else item})
    matching=[entry for entry in entries if not query or query.casefold() in (str(entry['key'])+' '+entry['label']+' '+(json.dumps(value[entry['key']],ensure_ascii=False) if isinstance(value[entry['key']],(dict,list)) else str(value[entry['key']]))).casefold()]
    return {'kind':'material_object','entries':matching[offset:offset+limit],'node':parts,'total':len(matching),'offset':offset,
            **_pipeline_field(value)}


def study_overview(record):
    return _cached_study_overview(record['record_id'],json.dumps(record['manifest'],sort_keys=True))

@lru_cache(maxsize=32)
def _cached_study_overview(record_id,manifest_json):
    record={'record_id':record_id,'manifest':json.loads(manifest_json)}
    def read(path):
        return store.read_blob_json(str(store.file_path(record_id,path)))
    return _study_overview(record,read)

@lru_cache(maxsize=16)
def _material_node_snapshot(path,node,query):
    return object_view(store.read_blob_json(path),node,0,10**9,query)


def material_view(path,node,offset,limit,query='',complete=False):
    """Resolve and search an immutable JSON node once, then slice only the selected page."""
    snapshot=_material_node_snapshot(path,node,query.casefold())
    result={**snapshot,'offset':offset}
    if snapshot['kind']=='material_array':result['items']=snapshot['items'][offset:offset+limit]
    if snapshot['kind']=='material_object':result['entries']=snapshot['entries'][offset:offset+limit]
    if snapshot['kind']=='material_scalar' and isinstance(snapshot['value'],str):
        result['text_length']=len(snapshot['value']);result['complete']=complete or len(snapshot['value'])<=1600
        if not result['complete']:result['value']=snapshot['value'][:1600]
    return result


def row_summary(row,position):
    """Only list identity and readable labels travel before a row is selected."""
    if not isinstance(row,dict):return {'_position':position}
    keys=('id','question_id','question','q','group','cohort','source_file','file','pdf_page','page','number')
    return {**{key:row[key] for key in keys if key in row},'_position':position}

def is_paired(row: dict) -> bool:
    return (isinstance(row, dict) and "question" in row
            and all(isinstance(row.get(key), dict) for key in ("previous", "new")))


@lru_cache(maxsize=128)
def has_pairs(path: str) -> bool:
    return is_paired(next(iter_jsonl(path), {}))


def paired_material(record: dict) -> str | None:
    for name in record.get("manifest", {}).get("files", {}):
        if name.startswith("files/") and name.endswith(".jsonl") and has_pairs(str(store.file_path(record["record_id"], name))):
            return name
    return None


@lru_cache(maxsize=16)
def _paired_index(path: str) -> list:
    index = []
    for i, row in enumerate(iter_jsonl(path)):
        before = (row.get("previous") or {}).get("complete")
        after = (row.get("new") or {}).get("complete")
        state = "unscored"
        if isinstance(before, bool) and isinstance(after, bool):
            state = ("improved" if after else "regressed") if before != after else "same"
        text = " ".join(str(row.get(key) or "") for key in ("id", "question_id", "question")).casefold()
        index.append((i, text, row.get("group") or row.get("cohort") or "", state))
    return index


def paired_page(path: Path, offset: int, limit: int, query: str, group: str, change: str) -> dict:
    index = _paired_index(str(path))
    counts = {"improved": 0, "regressed": 0, "same": 0, "unscored": 0}
    indices, groups = [], set()
    query = query.strip().casefold()
    for i, text, cohort, state in index:
        if cohort:
            groups.add(cohort)
        if (not group or group == cohort) and query in text:
            counts[state] += 1
            if not change or change == state:
                indices.append(i)
    return {"kind": "paired_questions", "items": selected_rows(path, indices[offset:offset + limit]),
            "offset": offset, "total": len(indices), "groups": sorted(groups), "change_counts": counts}


@lru_cache(maxsize=32)
def _condition_measures(path: str) -> list:
    rows = iter_jsonl(path)
    first = next(rows, {})
    if not isinstance(first, dict):
        return []
    conditions = [key.removesuffix("_complete") for key in first if key.endswith("_complete")
                  and key.removesuffix("_complete") + "_prompt_tokens" in first
                  and key.removesuffix("_complete") + "_sources" in first]
    if not conditions:
        return []
    from itertools import chain
    totals = {key: dict(condition=key, complete=0, scored=0, sources=0, source_rows=0,
                        tokens=0, token_rows=0) for key in conditions}
    for row in chain([first], rows):
        for key, measure in totals.items():
            complete = row.get(key + "_complete")
            if isinstance(complete, bool):
                measure["complete"] += complete
                measure["scored"] += 1
            for field, total, count in (("_sources", "sources", "source_rows"), ("_prompt_tokens", "tokens", "token_rows")):
                value = row.get(key + field)
                if type(value) in (int, float):
                    measure[total] += value
                    measure[count] += 1
    return list(totals.values())


def condition_measures(record: dict) -> dict | None:
    for name in record["manifest"]["files"]:
        if name.startswith("files/") and name.endswith(".jsonl"):
            rows = _condition_measures(str(store.file_path(record["record_id"], name)))
            if rows:
                return {"path": name, "rows": rows}
    return None

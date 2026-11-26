from app.experiments.catalog import page

def test_grouping_happens_before_paging_and_preserves_records(lab_env):
    rows=[{'record_id':str(i),'kind':'version','created_at':'','status':'done','filename':f'manual{i%4}.pdf'} for i in range(70)]
    result=page(rows,offset=0,limit=2,group_stage='pdf',searchable=lambda row:[])
    assert result['total']==4 and result['record_total']==70 and len(result['records'])==2
    assert sum(len(row['members']) for row in result['records'])==36

def test_search_stages_group_by_execution_not_only_question(lab_env):
    rows=[{'record_id':f'{run}-{step}','kind':'work','run_group':run,'question':'같은 질문','status':'done','created_at':''} for run in ['a','b'] for step in ['dense','bm25','fusion','rerank']]
    result=page(rows,offset=0,limit=12,group_stage='search',searchable=lambda row:[])
    assert result['total']==2
    assert all(len(row['members'])==4 for row in result['records'])

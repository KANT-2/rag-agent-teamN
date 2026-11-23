"""누가 무엇을 볼 수 있는지 (SQL 조건).

규칙은 하나다: 개인 작업(rag_work)에 딸린 기록은 그 작업의 주인만 보고, 작업에 딸리지 않은 기록은 팀 모두가 본다.
실험·작업 큐·저장된 단계 설정은 팀이 함께 쓰는 기록이라 가리지 않는다.

각 함수는 SQL 조건 문자열을 돌려주며, 조건 하나당 매개변수 owner 를 하나 받는다.
"""
from __future__ import annotations


def work_visible(work_id_sql: str) -> str:
    """work_id_sql 이 NULL(팀 기록)이거나 owner 의 작업이면 참."""
    return (f"NOT EXISTS (SELECT 1 FROM rag_work w_access WHERE w_access.work_id={work_id_sql} "
            "AND w_access.owner IS NOT ?)")


def trace_visible(trace_id_sql: str) -> str:
    """Trace 가 개인 작업에 딸렸으면 그 주인에게만 참."""
    return work_visible(f"(SELECT work_id FROM work_traces WHERE trace_id={trace_id_sql})")

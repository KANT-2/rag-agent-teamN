"""로그인한 Lab 팀원은 작업 산출물과 Trace를 함께 조회한다.

로그인 검사는 API 경계에서 수행한다. 작업 변경·취소와 개인 인증 정보는
각 기능의 기존 소유자 검사를 계속 사용한다.
"""
from sqlalchemy import true


def work_visible(work_id, owner: str):
    return true()


def trace_visible(trace_id, owner: str):
    return true()

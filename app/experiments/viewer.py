"""Small result pages and one selected question. Answer bodies are loaded on selection."""
from __future__ import annotations

from hashlib import sha256

from sqlalchemy import and_, func, or_, select, union
from sqlalchemy.exc import NoResultFound

from app.experiments import runner
from app.storage import db
from app.storage.models import EvalResult, Experiment, Job, Run
from app.workers import queue


FIELDS = ('run_id', 'trace_id', 'question_id', 'question', 'repeat', 'first_gold_rank',
          'validation_status', 'latency_ms', 'answer_correct', 'error', 'has_answer', 'has_gold')


def latest_job(exp_id: str) -> dict | None:
    rows = db.rows(select(Job.job_id, Job.status, Job.progress, Job.error, Job.updated_at)
                   .where(Job.kind == queue.RUN_EXPERIMENT, Job.payload['experiment_id'].as_string() == exp_id)
                   .order_by(Job.created_at.desc(), Job.job_id.desc()).limit(1))
    return rows[0] if rows else None


def _meta(exp_id: str):
    result = EvalResult.result
    fields = [EvalResult.run_id.label('run_id'), Run.created_at.label('created_at'),
              func.coalesce(result['repeat'].as_integer(), 0).label('repeat')]
    for key in ('trace_id', 'question_id', 'question', 'validation_status', 'error'):
        fields.append(result[key].as_string().label(key))
    fields += [result['first_gold_rank'].as_integer().label('first_gold_rank'),
               result['latency_ms'].as_float().label('latency_ms'),
               result['answer_correct'].as_boolean().label('answer_correct'),
               result['has_gold'].as_boolean().label('has_gold'),
               (func.length(func.coalesce(result['answer'].as_string(), '')) > 0).label('has_answer')]
    return (select(*fields).join(Experiment, Experiment.experiment_id == EvalResult.experiment_id)
            .outerjoin(Run, Run.run_id == EvalResult.run_id)
            .where(EvalResult.experiment_id == exp_id, Run.experiment_attempt.is_(Experiment.active_attempt)))


def result_page(exp_id: str, comparison: str | None = None, *, offset: int = 0, limit: int = 40,
                search: str = '', view: str = 'all') -> dict:
    a_exp = runner.get_experiment(exp_id, compact=True)
    b_exp = runner.get_experiment(comparison, compact=True) if comparison and comparison != exp_id else None
    a = _meta(exp_id).subquery('a')
    b = _meta(comparison).subquery('b') if b_exp else None
    key_query = select(a.c.question_id, a.c.repeat, a.c.question)
    if b is not None:
        key_query = union(key_query, select(b.c.question_id, b.c.repeat, b.c.question))
    keys = key_query.subquery('keys')
    statement = select(keys.c.question_id, keys.c.repeat, *[a.c[key].label('a_' + key) for key in FIELDS])
    statement = statement.select_from(keys.outerjoin(a, and_(a.c.question_id == keys.c.question_id, a.c.repeat == keys.c.repeat, a.c.question == keys.c.question)))
    if b is not None:
        statement = statement.add_columns(*[b.c[key].label('b_' + key) for key in FIELDS])
        statement = statement.outerjoin(b, and_(b.c.question_id == keys.c.question_id, b.c.repeat == keys.c.repeat, b.c.question == keys.c.question))
    question = func.coalesce(a.c.question, b.c.question) if b is not None else a.c.question
    if search:
        statement = statement.where(func.lower(question).contains(search.lower(), autoescape=True))
    if view == 'errors':
        statement = statement.where(or_(a.c.error.is_not(None), b.c.error.is_not(None)) if b is not None else a.c.error.is_not(None))
    elif view == 'unjudged':
        statement = statement.where(or_(and_(a.c.has_answer, a.c.answer_correct.is_(None)),
            and_(b.c.has_answer, b.c.answer_correct.is_(None))) if b is not None else and_(a.c.has_answer, a.c.answer_correct.is_(None)))
    elif b is not None and view in ('changed', 'improved', 'regressed'):
        left, right = func.coalesce(a.c.first_gold_rank, 999), func.coalesce(b.c.first_gold_rank, 999)
        condition = left != right if view == 'changed' else right < left if view == 'improved' else right > left
        statement = statement.where(a.c.run_id.is_not(None), b.c.run_id.is_not(None), a.c.has_gold, b.c.has_gold, condition)
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    order = func.coalesce(a.c.created_at, b.c.created_at) if b is not None else a.c.created_at
    records = db.rows(statement.order_by(keys.c.repeat, order, keys.c.question_id).offset(offset).limit(limit))
    rows = [{'key': f"{row['repeat']}:{row['question_id']}:{sha256((row.get('a_question') or row.get('b_question') or '').encode()).hexdigest()[:16]}", 'question_id': row['question_id'], 'repeat': row['repeat'],
             'question': row.get('a_question') or row.get('b_question'),
             'a': {key: row['a_' + key] for key in FIELDS} if row.get('a_run_id') else None,
             'b': {key: row.get('b_' + key) for key in FIELDS} if row.get('b_run_id') else None} for row in records]
    attempt = f"{exp_id}:{a_exp['active_attempt']}:{comparison or ''}:{(b_exp or {}).get('active_attempt')}"
    return {'attempt_id': attempt, 'rows': rows, 'total': total, 'offset': offset}


def result_detail(exp_id: str, run_id: str) -> dict:
    records = runner.experiment_results(exp_id, run_id)
    if not records:
        raise NoResultFound('현재 실험의 문항 결과를 찾을 수 없습니다.')
    return records[0]

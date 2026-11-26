#!/usr/bin/env python3
"""Measure the actual trace-list SELECTs on a read-only snapshot, without an ORM engine.

Usage: .venv/bin/python scripts/benchmark_trace_list.py --db /path/to/copy.sqlite3
The connection uses mode=ro + query_only. No migrations, WAL setup or writes run.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
os.environ['RAG_SKIP_DOTENV']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy.dialects import sqlite
from app.storage import db
from app.learning import traces

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,required=True)
    parser.add_argument('--search',default='')
    args=parser.parse_args()
    connection=sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True)
    connection.execute('PRAGMA query_only=ON');connection.row_factory=sqlite3.Row
    timings=[]
    def rows(statement):
        sql=str(statement.compile(dialect=sqlite.dialect(),compile_kwargs={'literal_binds':True}))
        started=time.perf_counter()
        result=[dict(row) for row in connection.execute(sql)]
        timings.append(time.perf_counter()-started)
        for row in result:
            for field in ('summary','output_reference','rows'):
                if isinstance(row.get(field),str):row[field]=json.loads(row[field])
        return result
    def scalar(statement):
        row=next(iter(rows(statement)),None)
        return next(iter(row.values())) if row else None
    # All storage reads are intercepted before calling the service. In particular,
    # db.get_engine() cannot configure WAL or create tables on the supplied copy.
    db.rows=rows;db.row=lambda query:next(iter(rows(query)),None);db.scalar=scalar
    try:
        started=time.perf_counter()
        result=traces.list_view('read-only-benchmark',search=args.search)
        print(json.dumps({'seconds':round(time.perf_counter()-started,4),'sql_seconds':round(sum(timings),4),
            'queries':len(timings),'page':len(result['records']),'total':result['total']},ensure_ascii=False))
    finally:connection.close()
if __name__=='__main__':main()

"""로컬 실행 결과를 공용 Lab 등록용 JSON으로 내보낸다. 인증 정보는 제외한다."""
import argparse
import json
from pathlib import Path
from app.experiments.transfer import export


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--work-id")
    selection.add_argument("--experiment-id")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bundle = export(work_id=args.work_id, experiment_id=args.experiment_id)
    args.output.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    print(f"등록용 결과 파일: {args.output}")


if __name__ == "__main__":
    main()

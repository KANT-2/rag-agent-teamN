"""운영자가 확인한 계정·이름을 DB에 등록한다. 이름 매핑을 코드에 저장하지 않는다."""
import argparse
from app.storage.team_members import rename


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("account")
    parser.add_argument("name")
    args = parser.parse_args()
    result = rename(args.account, args.name)
    print(f"{result['display_name']} · {result['account']}")


if __name__ == "__main__":
    main()

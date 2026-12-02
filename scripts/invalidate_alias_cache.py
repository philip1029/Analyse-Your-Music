# -*- coding: utf-8 -*-
"""
invalidate_alias_cache.py

data/rules/artist_aliases.txt 에 등록된 아티스트(원본 이름·교체 이름 둘 다)의 태그(장르) 캐시를 지워서 다시 받게 한다.
별칭 파일을 고친 뒤에, 옛 이름으로 받아 둔 태그가 남아 있을 때 쓴다 (예전에는 데이터 구역의 버튼이었다).

  - 기본은 dry-run: 지울 파일만 보여 준다. 실제로 지우려면 --apply.
  - 지우는 것은 backend/cache/artists/ 의 태그 캐시뿐이다 (스크로블 CSV 는 건드리지 않는다). 지운 태그는
    다음 새로고침 때(또는 scripts/fill_artist_tags.py) 다시 채워진다.

사용법
------
    python3 scripts/invalidate_alias_cache.py             # 지울 캐시 파일 목록만 확인
    python3 scripts/invalidate_alias_cache.py --apply     # 실제로 지우기
    python3 scripts/invalidate_alias_cache.py --json      # 마지막 줄에 결과를 JSON 한 줄로

종료 코드: 0 = 성공(지울 게 없어도).
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.lastfm import client  # noqa: E402


def run(apply: bool) -> dict:
    files = client.aliased_cache_files()
    names = [p.name for p in files]
    if apply:
        client.invalidate_aliased_cache()
    return {"ok": True, "applied": apply, "count": len(names), "files": names}


def main() -> int:
    ap = argparse.ArgumentParser(description="별칭 파일에 등록된 아티스트의 태그 캐시를 지운다 (기본은 dry-run)")
    ap.add_argument("--apply", action="store_true", help="실제로 지운다 (없으면 목록만 보여 준다)")
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로 출력")
    args = ap.parse_args()

    result = run(args.apply)
    if not args.json:
        for name in result["files"]:
            print(("삭제: " if args.apply else "지울 파일: ") + name)
        print(f"{'삭제 완료' if args.apply else 'dry-run'}: 태그 캐시 {result['count']}개"
              + ("" if args.apply or not result["count"] else " (--apply 를 붙이면 지웁니다)"))
    else:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

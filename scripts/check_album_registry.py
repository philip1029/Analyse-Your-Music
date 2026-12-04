# -*- coding: utf-8 -*-
"""
check_album_registry.py

내 앨범이 MusicBrainz 에 등록된 이름과 같은지 전부 확인해서 data/album_registry.json 에 저장한다 (Library 의 "앨범 이름 맞추기"의 바탕).
이름이 다르면(예: To Heart → To Heart Original Sound Track) 등록된 이름 후보를 함께 남긴다. 판정 규칙은 backend/app/album_registry.py 의 설명을 볼 것.

  - 이 스크립트는 확인만 한다. 스크로블 CSV 는 건드리지 않고, 이름을 바꾸는 일은 화면에서 후보를 골라서 한다 (추측으로 바꾸지 않는다).
  - 많이 들은 앨범부터 하고, 중간에 멈춰도(Ctrl-C) 지금까지의 결과가 저장된다. 다시 실행하면 확인 안 한 것부터 이어서 한다.
  - MusicBrainz 는 초당 1회 제한이라 앨범당 1~3초가 걸린다 (앨범 2천 개면 처음 한 번 1시간 안팎). 일시적 오류는 저장하지 않는다.
  - 새로고침(스크롭 불러오기) 뒤에도 서버가 새 앨범만 이 스크립트로 자동 확인한다.

사용법
------
    .venv/bin/python scripts/check_album_registry.py              # 확인 안 한 앨범 전부 (이어서 실행 가능)
    .venv/bin/python scripts/check_album_registry.py --limit 40   # 일부만
    .venv/bin/python scripts/check_album_registry.py --list       # 네트워크 없이: 등록 안 된 이름과 후보를 터미널에 출력
    .venv/bin/python scripts/check_album_registry.py --dry-run    # 네트워크 없이 규모만 확인
    .venv/bin/python scripts/check_album_registry.py --json       # 마지막 줄에 결과를 JSON 한 줄로

종료 코드: 0 = 성공(이미 돌고 있어서 끝낸 경우 포함).
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import pandas as pd  # noqa: E402

from app import album_registry as reg  # noqa: E402
from app.album_years import album_pairs  # noqa: E402
from app.data_file import find_scrobble_csv  # noqa: E402
from app.musicbrainz import MusicBrainz  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="앨범 이름이 MusicBrainz 에 등록된 이름과 같은지 확인 (이어서 실행 가능)")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--limit", type=int, default=0, help="이번에 확인할 최대 앨범 수 (0 = 전부)")
    ap.add_argument("--list", action="store_true", help="네트워크 없이 등록 안 된 이름과 후보만 출력")
    ap.add_argument("--dry-run", action="store_true", help="네트워크 없이 규모만 보여 줌")
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로 출력")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    csv_path = find_scrobble_csv(data_dir)
    if not csv_path:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    pairs = album_pairs(pd.read_csv(csv_path, encoding="utf-8-sig").fillna(""))
    cache_path = data_dir / reg.CACHE_NAME
    cache = reg.load_cache(cache_path)
    say = (lambda *_a, **_k: None) if args.json else print

    if args.list:
        out = reg.list_items(pairs, cache, "unregistered", "", 100000, 0)
        for it in out["items"]:
            say(f"{it['album']}  —  {it['artist']} ({it['plays']}회)")
            for c in it["candidates"]:
                say(f"    → {c['title']}  [{c['artist']}{' · ' + c['year'] if c['year'] else ''}{'' if c['same_artist'] else ' · 아티스트가 달라요'}]")
        say(f"등록 안 된 이름 {out['total']}개 · 상태별 {out['counts']}")
        if args.json:
            print(json.dumps({"counts": out["counts"]}))
        return 0

    todo = sum(1 for a, b, _ in pairs if a and b and reg.state_of(cache.get(reg.cache_key(a, b))) == "unchecked")
    say(f"앨범 {len(pairs)}개 · 이번에 확인할 앨범 {todo}개" + (f" (최대 {args.limit}개)" if args.limit else ""))
    if not todo or args.dry_run:
        n = min(todo, args.limit) if args.limit else todo
        if args.dry_run:
            say(f"(dry-run) 예상 {n * 2 / 60:.0f}분 안팎. 실제로 하려면 --dry-run 없이 실행하세요.")
        if args.json:
            print(json.dumps({"checked": 0, "remaining": todo}))
        return 0

    if not reg.try_lock(data_dir):                # 서버·다른 터미널이 이미 확인 중이면 겹치지 않게 바로 끝낸다
        say("이미 앨범 이름을 확인하는 중이에요. 끝난 뒤에 다시 실행하세요.")
        if args.json:
            print(json.dumps({"checked": 0, "remaining": todo, "busy": True}))
        return 0

    def progress(done):
        reg.touch(data_dir)
        reg.save_cache(cache_path, cache)
        say(f"  {done}개 확인 …", flush=True)

    stats = {"checked": 0, "remaining": todo}
    try:
        cache = reg.load_cache(cache_path)         # 잠그고 나서 다시 읽는다: 앞서 돌던 확인이 방금 끝났다면 그 위에서 이어 간다
        stats = reg.scan(pairs, cache, MusicBrainz(), args.limit, progress)
    except KeyboardInterrupt:
        say("\n중단합니다. 지금까지의 결과를 저장합니다.")
    finally:
        reg.save_cache(cache_path, cache)
        reg.unlock(data_dir)
    if args.json:
        print(json.dumps(stats))
    else:
        print(f"완료: 확인 {stats['checked']} (등록됨 {stats.get('registered', 0)}, 등록 안 된 이름 {stats.get('unregistered', 0)}), "
              f"오류로 보류 {stats.get('errors', 0)}, 남음 {stats['remaining']}")
        if stats.get("stopped_early"):
            print("MusicBrainz 에 연달아 닿지 않아 멈췄어요. 잠시 뒤에 다시 실행하면 이어서 합니다.")
        print("등록 안 된 이름 보기: .venv/bin/python scripts/check_album_registry.py --list  (바꾸기는 화면의 ‘앨범 이름 맞추기’에서)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

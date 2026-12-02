# -*- coding: utf-8 -*-
"""
import_lastfm_export.py

Last.fm 기록 내보내기 JSON(user.getrecenttracks 응답 페이지를 그대로 모은 파일, 예: recenttracks-<유저>-<시각>.json)에서
스크로블 CSV 에 없는 **최근 기록**을 source="L" 행으로 채운다. Last.fm API 가 Pro 전용이 되어 callData.py 로 받을 수 없을 때
쓰는 대체 경로다.

규칙
----
  - 기본은 CSV 의 마지막 Last.fm(L) 기록 **이후**만 넣는다. 그 이전 기록은 이미 CSV 에 정리된 상태로 있고, 표기 통일·전처리를
    거친 뒤라 원본과 이름이 달라 같은 재생이 중복으로 들어갈 수 있기 때문이다. --since 로 시작을 바꿀 수 있다.
  - 이미 있는 재생은 넣지 않는다: CSV 나 전처리 제거 기록(preprocess_removed.csv)에 같은 초 + 같은 곡명(대소문자·띄어쓰기
    무시)이 있으면 같은 재생으로 본다 (ListenBrainz 에서 받은 B 행, Apple A 행 포함).
  - 지금 재생 중(nowplaying)·시각 없는 항목은 뺀다. 파일 안에서 겹치는 항목도 한 번만 넣는다.
  - 기본은 dry-run. --apply 면 백업(.bak_lastfmexport_*.gz) 뒤 원자적으로 쓰고, 넣은 행을 data/lastfm_export_import_log.csv 에 남긴다.
  - 넣은 뒤에는 평소처럼 preprocess.py → normalize_artists.py → normalize_titles.py 를 돌린다 (앱의 새로고침과 같은 정리).

사용법
------
    python3 scripts/import_lastfm_export.py ~/Downloads/recenttracks-<유저>-<시각>.json            # dry-run
    python3 scripts/import_lastfm_export.py ~/Downloads/recenttracks-<유저>-<시각>.json --apply
"""

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from callData import last_lastfm_uts, parse_tracks, read_existing, _sort_key  # noqa: E402
from csv_backup import make_backup  # noqa: E402
from fetch_listenbrainz import known_play_keys, play_key  # noqa: E402
from preprocess import find_data_csv, write_csv_atomic  # noqa: E402

ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
KST = timezone(timedelta(hours=9))
LOG_NAME = "lastfm_export_import_log.csv"
LOG_FIELDS = ["uts", "utc_time", "artist", "album", "track", "source", "file", "added_at"]


def load_tracks(path):
    """내보내기 JSON 의 여러 모양(페이지 목록 / recenttracks 응답 하나 / 트랙 목록)을 트랙 목록으로 편다."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    pages = data if isinstance(data, list) else [data]
    tracks = []
    for p in pages:
        if isinstance(p, list):
            tracks += [t for t in p if isinstance(t, dict)]
        elif isinstance(p, dict):
            if isinstance(p.get("recenttracks"), dict):
                p = p["recenttracks"]
            t = p.get("track")
            if t is None and ("name" in p and "date" in p):
                tracks.append(p)                            # 트랙 하나
            elif isinstance(t, list):
                tracks += [x for x in t if isinstance(x, dict)]
            elif isinstance(t, dict):
                tracks.append(t)
    return tracks


def plan(tracks, existing, data_dir, since_uts):
    """(넣을 행 시간순, 이유별 개수)."""
    rows = parse_tracks({"recenttracks": {"track": tracks}})
    stats = Counter(total=len(tracks), no_timestamp_or_nowplaying=len(tracks) - len(rows))
    have = known_play_keys(existing, data_dir)
    new, seen = [], set()
    for r in sorted(rows, key=lambda r: int(r["uts"])):
        u = int(r["uts"])
        if since_uts is not None and u <= since_uts:
            stats["before_since"] += 1
            continue
        k = play_key(u, r["track"])
        if k in have:
            stats["already_recorded"] += 1
            continue
        if k in seen:
            stats["duplicate_in_file"] += 1
            continue
        seen.add(k)
        new.append(r)
    stats["to_add"] = len(new)
    return new, stats


def main():
    ap = argparse.ArgumentParser(description="Last.fm 내보내기 JSON 으로 CSV 의 최근 빈 구간을 채운다 (기본 dry-run)")
    ap.add_argument("file", help="Last.fm 내보내기 JSON (recenttracks-*.json)")
    ap.add_argument("--since", help="YYYY-MM-DD (한국 시간). 이 날짜부터 넣는다 (기본: CSV 의 마지막 Last.fm 기록 이후)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    csv_path = find_data_csv(DATA_DIR)
    if csv_path is None:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    header, existing = read_existing(csv_path)
    since = (int(datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=KST).timestamp()) - 1 if args.since
             else last_lastfm_uts(existing))
    new, stats = plan(load_tracks(args.file), existing, csv_path.parent, since)

    by_day = Counter(datetime.fromtimestamp(int(r["uts"]), KST).strftime("%Y-%m-%d") for r in new)
    result = {"applied": False, "file": csv_path.name, "since_uts": since, "stats": dict(stats), "by_day_kst": dict(sorted(by_day.items())),
              "backup": None}
    if not args.json:
        start = f"{datetime.fromtimestamp(since, KST):%Y-%m-%d %H:%M} KST 이후" if since else "처음부터"
        print(f"[{'apply' if args.apply else 'dry-run'}] {csv_path.name}: {start}")
        print(f"  내보내기 항목 {stats['total']:,}개 → 넣을 행 {len(new)}개, 뺀 것 "
              f"{ {k: v for k, v in stats.items() if k not in ('total', 'to_add') and v} }")
        for d, n in sorted(by_day.items()):
            print(f"    {d}: {n}개")
    if args.apply and new:
        result["backup"] = make_backup(csv_path, "lastfmexport").name
        write_csv_atomic(csv_path, header, sorted(new + existing, key=_sort_key))
        log_path = csv_path.parent / LOG_NAME
        old = []
        if log_path.exists():
            with open(log_path, newline="", encoding="utf-8-sig") as f:
                old = list(csv.DictReader(f))
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        write_csv_atomic(log_path, LOG_FIELDS, old + [{**r, "file": Path(args.file).name, "added_at": now} for r in new])
        result["applied"] = True
        if not args.json:
            print(f"  반영 완료 (백업: {result['backup']}, 기록: {LOG_NAME}). 이어서 preprocess → normalize_artists → normalize_titles 를 돌리세요.")
    elif not args.json:
        print("  (dry-run: 파일은 수정하지 않았습니다. 반영하려면 --apply)" if not args.apply else "  넣을 행이 없어 파일을 수정하지 않았습니다.")
    if args.json:
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    from csv_backup import data_lock
    with data_lock():          # 다른 정리 작업·앱의 쓰기와 동시에 CSV 를 고치지 않게
        main()

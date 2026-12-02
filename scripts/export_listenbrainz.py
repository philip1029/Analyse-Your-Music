# -*- coding: utf-8 -*-
"""
export_listenbrainz.py

정리를 마친 스크로블 CSV 를 ListenBrainz 가져오기(listenbrainz.org/settings/import) 용 파일로 바꾼다.
청취 하나를 JSON 한 줄로 적은 listens.jsonl 을 만들고 ZIP 으로 묶는다. 이 스크립트는 아무것도 올리지 않는다.
만든 ZIP 은 사용자가 직접 ListenBrainz 가져오기 화면에 올린다.

넣는 행
-------
  - A(Apple 재생 로그로 채운 행), L(Last.fm 스크로블)
  - M(로컬 파일 재생)은 기본으로 뺀다: 직접 만든 파일·개인 녹음이 섞여 있고, 그중 일부는 시각을 추정한 행이다.
    ListenBrainz 기록은 공개이므로 --include-local 을 줄 때만 넣고, 그때도 추정 시각 행(local_plays_log.csv 의
    estimated=1)은 넣지 않는다.
  - B(ListenBrainz 에서 받은 행)도 넣되, 지금 ListenBrainz 에 있는 것은 아래 "이미 있는 청취" 확인으로 빠진다
    (ListenBrainz 기록을 지우고 다시 올릴 때 B 행이 사라지지 않게). --offline 이면 확인할 수 없으므로 B 는 넣지 않는다.

빼는 행 (이유별 개수를 보고한다)
  - 아티스트나 곡명이 비어 있음 (ListenBrainz 필수 값), 시각이 2002-10-01 이전 (ListenBrainz 최소 시각)
  - 같은 초·아티스트·곡명이 겹치는 행 (뒤의 것)
  - (파일을 만들기 전에) 정리하지 않은 Apple·스크로블 이중 기록이 남아 있으면 아예 만들지 않는다 (dedupe_al_doubles.py).
  - **이미 ListenBrainz 에 있는 청취** (같은 초 + 대소문자·띄어쓰기를 무시한 곡명). 만들기 전에 ListenBrainz 에서 내 청취를
    읽어 와 비교한다. ListenBrainz 는 시각과 곡 정보가 글자까지 같아야 중복으로 거르므로, 표기가 조금 다른 같은 재생
    (예: FastScrobbler 가 보낸 것)이 두 번 들어가지 않게 여기서 뺀다. --offline 이면 이 확인을 건너뛴다.
  - 한 줄이 ListenBrainz 한도(10,240바이트)를 넘음

각 청취에 붙이는 정보 (additional_info)
  submission_client = "Analyse Your Music", submission_client_version = VERSION 파일,
  original_submission_client = Last.fm / Apple Music (Play Activity export) / Apple Music library (local file),
  A 행은 music_service = "music.apple.com", 그리고 aym_source = L/A/M (나중에 이 업로드분만 골라낼 수 있게).

사용법
------
    python3 scripts/export_listenbrainz.py --day 2026-11-28            # 하루 치 시험 파일 (한국 시간 기준 날짜)
    python3 scripts/export_listenbrainz.py                              # 전체
    python3 scripts/export_listenbrainz.py --start 2025-01-01 --end 2025-12-31
결과: data/exports/listenbrainz_import_<범위>.zip (안에 listens.jsonl) 과 요약.
"""

import argparse
import csv
import json
import os
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent / "backend"))
from app import timeutil  # noqa: E402
from normalize_artists import simple_key  # noqa: E402
from preprocess import find_data_csv  # noqa: E402

ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
LISTEN_MINIMUM_TS = 1033430400              # ListenBrainz 가 받는 가장 이른 시각 (2002-10-01 UTC)
MAX_LISTEN_SIZE = 10240                     # ListenBrainz 청취 하나의 최대 크기 (바이트)
CLIENT = "Analyse Your Music"
ORIGIN = {
    "L": "Last.fm",
    "A": "Apple Music (Play Activity export)",
    "M": "Apple Music library (local file)",
    "B": "ListenBrainz",
}


def client_version():
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def estimated_local_keys(data_dir):
    """fill_local_plays 가 시각을 추정해 넣은 행의 키 (같은 초 + 곡명). 기록이 없으면 None."""
    path = Path(data_dir) / "local_plays_log.csv"
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {(str(r.get("uts", "")).strip(), simple_key(r.get("track", ""))) for r in csv.DictReader(f)
                if str(r.get("estimated", "")).strip() == "1"}


def to_listen(row, version):
    info = {"submission_client": CLIENT, "original_submission_client": ORIGIN[row["source"]], "aym_source": row["source"]}
    if version:
        info["submission_client_version"] = version
    if row["source"] == "A":
        info["music_service"] = "music.apple.com"
    md = {"artist_name": row["artist"].strip(), "track_name": row["track"].strip(), "additional_info": info}
    album = (row.get("album") or "").strip()
    if album:
        md["release_name"] = album
    return {"listened_at": int(row["uts"]), "track_metadata": md}


def listenbrainz_keys(token=None, username=None, get=None, sleep=time.sleep, now=time.time):
    """이미 ListenBrainz 에 있는 내 청취의 (초, 곡명 키) 집합과 유저네임. 받지 못하면 FetchError."""
    import requests
    import fetch_listenbrainz as lb
    get = get or requests.get
    user = lb.resolve_username(get, token, username, sleep)
    listens, _ = lb.fetch_listens(get, user, token, None, int(now()), sleep)
    return {(int(li["listened_at"]), simple_key((li.get("track_metadata") or {}).get("track_name", ""))) for li in listens}, user


def build(rows, sources=("L", "A"), start_uts=None, end_uts=None, estimated=None, version=None, on_listenbrainz=frozenset()):
    """(청취 목록 시간순, 빠진 이유별 개수, 넣은 소스별 개수). on_listenbrainz: 이미 올라가 있는 (초, 곡명 키)."""
    skipped, included, out, seen = Counter(), Counter(), [], set()
    for r in rows:
        src = (r.get("source") or "L").strip()
        uts = str(r.get("uts", "")).strip()
        if not uts.isdigit():
            skipped["bad_timestamp"] += 1
            continue
        u = int(uts)
        if (start_uts is not None and u < start_uts) or (end_uts is not None and u >= end_uts):
            continue                                         # 범위 밖은 보고하지 않는다
        if src not in sources:
            skipped[f"source_{src}"] += 1
            continue
        if u < LISTEN_MINIMUM_TS:
            skipped["before_2002_10"] += 1
            continue
        if not (r.get("artist") or "").strip():
            skipped["empty_artist"] += 1
            continue
        if not (r.get("track") or "").strip():
            skipped["empty_track"] += 1
            continue
        if src == "M" and (estimated is None or (uts, simple_key(r["track"])) in estimated):
            skipped["local_estimated_time"] += 1             # 추정 시각 (기록 파일이 없으면 M 전체를 추정으로 본다)
            continue
        if (u, simple_key(r["track"])) in on_listenbrainz:
            skipped["already_on_listenbrainz"] += 1
            continue
        key = (u, r["artist"].strip(), r["track"].strip())
        if key in seen:
            skipped["duplicate"] += 1
            continue
        listen = to_listen(r, version)
        if len(json.dumps(listen, ensure_ascii=False).encode("utf-8")) > MAX_LISTEN_SIZE:
            skipped["too_large"] += 1
            continue
        seen.add(key)
        included[src] += 1
        out.append(listen)
    out.sort(key=lambda li: li["listened_at"])
    return out, skipped, included


def write_zip(listens, zip_path):
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(li, ensure_ascii=False) + "\n" for li in listens).encode("utf-8")
    tmp = zip_path.with_name(zip_path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("listens.jsonl", data)
    tmp.replace(zip_path)
    return len(data)


def _kst_day(text):
    """설정한 시간대(.env 의 TIMEZONE, 앱의 날짜 기준과 같게)의 YYYY-MM-DD 00:00 의 UNIX 초. (이름은 옛 KST 고정 때 것을 유지한다)"""
    return timeutil.day_start_uts(text)


def main():
    ap = argparse.ArgumentParser(description="정리한 스크로블을 ListenBrainz 가져오기용 ZIP(listens.jsonl)으로 만든다")
    ap.add_argument("--day", help="YYYY-MM-DD 하루만 (한국 시간)")
    ap.add_argument("--start", help="YYYY-MM-DD 부터 (한국 시간, 포함)")
    ap.add_argument("--end", help="YYYY-MM-DD 까지 (한국 시간, 포함)")
    ap.add_argument("--include-local", action="store_true", help="M(로컬 파일 재생)도 넣는다 (추정 시각 행은 빼고)")
    ap.add_argument("--out", help="ZIP 경로 (기본: data/exports/listenbrainz_import_<범위>.zip)")
    ap.add_argument("--offline", action="store_true", help="ListenBrainz 에 이미 있는 청취를 확인하지 않는다 (중복이 생길 수 있음)")
    ap.add_argument("--skip-double-check", action="store_true",
                    help="정리하지 않은 Apple·스크로블 이중 기록이 있어도 만든다 (권하지 않음)")
    ap.add_argument("--json", action="store_true", help="요약을 JSON 한 줄로 출력")
    args = ap.parse_args()

    on_lb, lb_user = frozenset(), None
    if not args.offline:
        from dotenv import load_dotenv
        import fetch_listenbrainz as lb
        load_dotenv(ROOT / ".env")
        token = (os.environ.get("LISTENBRAINZ_TOKEN") or "").strip() or None
        username = (os.environ.get("LISTENBRAINZ_USERNAME") or "").strip() or None
        if not token and not username:
            raise SystemExit("ListenBrainz 토큰이나 유저네임(.env 의 LISTENBRAINZ_TOKEN / LISTENBRAINZ_USERNAME)이 없어 "
                             "이미 올라간 청취를 확인할 수 없어요. 확인 없이 만들려면 --offline 을 주세요.")
        try:
            on_lb, lb_user = listenbrainz_keys(token, username)
        except lb.FetchError as e:
            raise SystemExit(f"ListenBrainz 에 이미 있는 청취를 확인하지 못했어요: {e} (확인 없이 만들려면 --offline)")

    csv_path = find_data_csv(DATA_DIR)
    if csv_path is None:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    start_day, end_day = (args.day, args.day) if args.day else (args.start, args.end)
    start_uts = _kst_day(start_day) if start_day else None
    end_uts = timeutil.day_end_uts(end_day) + 1 if end_day else None
    label = start_day if args.day else f"{start_day or 'all'}_{end_day or 'all'}" if (start_day or end_day) else "all"

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    # 올리기 전 검사: 같은 재생이 Apple 기록(A)과 스크로블(L/B)로 두 번 들어간 것이 남아 있으면 만들지 않는다.
    # (2026-12 첫 업로드 때 이 검사 없이 올려 약 2,400개가 두 번 들어갔다.)
    double_check = "skipped (--skip-double-check)"
    if not args.skip_double_check:
        import dedupe_al_doubles as dd
        from preprocess import setting
        pending = dd.pending_removals(DATA_DIR, setting("APPLE_ACTIVITY_DIR"), rows)
        if pending:
            raise SystemExit(f"정리하지 않은 Apple·스크로블 이중 기록이 {pending:,}개 있어요. 먼저 정리하세요:\n"
                             f"  python3 scripts/dedupe_al_doubles.py            # 목록 확인 (dry-run)\n"
                             f"  python3 scripts/dedupe_al_doubles.py --apply    # 반영 (앱의 새로고침도 자동으로 합니다)")
        double_check = "ok" if pending == 0 else "Apple 데이터가 없어 확인하지 못함"
    sources = ("L", "A") + (("M",) if args.include_local else ()) + (() if args.offline else ("B",))
    listens, skipped, included = build(rows, sources, start_uts, end_uts, estimated_local_keys(DATA_DIR), client_version(), on_lb)
    if not listens:
        raise SystemExit("이 범위에 넣을 청취가 없습니다.")
    zip_path = Path(args.out) if args.out else DATA_DIR / "exports" / f"listenbrainz_import_{label}.zip"
    size = write_zip(listens, zip_path)

    first = timeutil.format_uts(listens[0]["listened_at"], "%Y-%m-%d %H:%M")
    last = timeutil.format_uts(listens[-1]["listened_at"], "%Y-%m-%d %H:%M")
    summary = {"zip": str(zip_path), "listens": len(listens), "listenbrainz_user": lb_user, "checked_listenbrainz": len(on_lb),
               "double_check": double_check, "by_source": dict(included), "skipped": dict(skipped),
               "first_kst": first, "last_kst": last, "jsonl_bytes": size, "zip_bytes": zip_path.stat().st_size}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
        return
    print(f"만든 파일: {zip_path}")
    print(f"  청취 {len(listens):,}개 ({first} ~ {last} {timeutil.short()}), 소스별 {dict(included)}")
    print(f"  뺀 행: {dict(skipped) or '없음'}")
    print(f"  ListenBrainz 확인: " + (f"{lb_user} 의 청취 {len(on_lb):,}개와 비교" if lb_user else "건너뜀 (--offline)"))
    print(f"  이중 기록 검사: {double_check}")
    print(f"  크기: listens.jsonl {size / 1e6:.2f}MB → ZIP {summary['zip_bytes'] / 1e6:.2f}MB")
    print("  올리기: listenbrainz.org/settings/import 에서 이 ZIP 을 선택하세요. (이 스크립트는 아무것도 올리지 않았습니다)")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
fetch_listenbrainz.py

ListenBrainz(GET /1/user/<이름>/listens)에서 새 청취 기록을 받아 스크로블 CSV 에 source="B" 행으로 더한다.
Last.fm API 가 2026-12-01부터 Pro 전용이 되어, 같은 스크로블러(FastScrobbler 등)가 ListenBrainz 에도 보내는 기록을 받는 경로다.
B 행은 Last.fm(L) 행과 같은 "기준 기록"으로 다룬다 (scripts/sources.py).

어디서부터 받나
---------------
  - 기준 시각 = 마지막 B 행의 시각 (B 행이 없으면 마지막 기준 기록 L/B 의 시각).
  - 그보다 OVERLAP_DAYS(14일) 앞부터 다시 훑는다. 늦게 도착한 기록(오프라인 재생)이나, 나중에 ListenBrainz 가
    Last.fm 기록을 가져와 과거 시각에 채워 넣은 기록을 놓치지 않기 위해서다. --since 로 더 앞부터 훑을 수 있다.

중복을 막는 방법 (이미 있는 기록은 넣지 않는다)
----------------------------------------------
  1. 원장(data/listenbrainz_ledger.csv)에 있는 청취(listened_at + recording_msid): 한 번 받은 청취는 다시 넣지 않는다.
     그래서 받은 뒤 이름을 바꾸거나(병합·표기 통일) 지운(전처리) 행이 되살아나지 않는다.
  2. CSV 나 전처리 제거 기록에 **같은 초 + 같은 곡명**(대소문자·띄어쓰기 무시)이 있는 청취: 같은 재생이 Last.fm(L) 이나
     Apple(A) 으로 이미 들어 있는 경우다. 아티스트 표기는 통일 과정에서 바뀌었을 수 있어 비교하지 않는다.

안전 규칙
---------
  - 받기를 다 끝낸 경우에만 저장한다 (중간 실패 시 파일을 건드리지 않음 → 다음 실행이 같은 범위를 다시 받는다).
  - 일시적 오류(네트워크, HTTP 5xx·429)는 기다렸다 다시 시도하고, 속도 제한 헤더(X-RateLimit-*)를 지킨다.
  - 원자적 쓰기, 처음 쓰기 전 백업(.bak_listenbrainz_*.gz), 기존 열·추가 열 유지.

설정 (.env)
-----------
  LISTENBRAINZ_TOKEN     (선택) 사용자 토큰. 있으면 유저네임을 몰라도 토큰으로 찾고, 요청 한도가 넉넉해진다.
  LISTENBRAINZ_USERNAME  (선택) 토큰이 없을 때 유저네임. 청취 기록은 공개라 토큰 없이도 읽을 수 있다.

사용법
------
    python3 scripts/fetch_listenbrainz.py
    python3 scripts/fetch_listenbrainz.py --since 2026-11-25     # 이 날짜(UTC)부터 다시 훑기
    python3 scripts/fetch_listenbrainz.py --json                 # 마지막 줄에 결과 JSON (앱이 읽는 용도)

종료 코드: 0 = 성공(새 기록이 없어도), 1 = 오류 (파일은 바뀌지 않는다).
"""

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from callData import read_existing, _sort_key  # noqa: E402
from csv_backup import make_backup  # noqa: E402
from normalize_artists import simple_key  # noqa: E402
from preprocess import find_data_csv, write_csv_atomic  # noqa: E402
from sources import BASELINE_SOURCES  # noqa: E402

ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
API = "https://api.listenbrainz.org/1"
SOURCE = "B"
PAGE_COUNT = 1000            # 한 번에 요청할 수 (서버가 더 작게 자르면 그만큼씩 받는다)
OVERLAP_DAYS = 14
RETRIES = 4
REQUEST_TIMEOUT = 20
LEDGER_NAME = "listenbrainz_ledger.csv"
LEDGER_FIELDS = ["listened_at", "recording_msid", "artist", "track", "status", "fetched_at"]


class FetchError(Exception):
    pass


# ---------------------------------------------------------------------------
# 기존 기록
# ---------------------------------------------------------------------------

def last_uts(rows, sources):
    best = None
    for r in rows:
        if (r.get("source") or "L") not in sources:
            continue
        u = str(r.get("uts") or "").strip()
        if u.isdigit() and (best is None or int(u) > best):
            best = int(u)
    return best


def play_key(uts, track):
    """같은 재생인지 보는 키: 같은 초 + 대소문자·띄어쓰기를 무시한 곡명."""
    return (int(uts), simple_key(track or ""))


def listen_id(listened_at, msid):
    return f"{int(listened_at)}|{msid or ''}"


def read_ledger(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def known_play_keys(rows, data_dir):
    keys = {play_key(r["uts"], r.get("track")) for r in rows if str(r.get("uts", "")).strip().isdigit()}
    removed = Path(data_dir) / "preprocess_removed.csv"
    if removed.exists():
        with open(removed, newline="", encoding="utf-8-sig") as f:
            keys |= {play_key(r["uts"], r.get("track")) for r in csv.DictReader(f) if str(r.get("uts", "")).strip().isdigit()}
    return keys


# ---------------------------------------------------------------------------
# ListenBrainz
# ---------------------------------------------------------------------------

USER_AGENT = "AnalyseYourMusic/0.2 (personal listening dashboard; https://github.com/philip1029/Analyse-Your-Music)"


def _headers(token):
    """ListenBrainz 는 "앱이름/버전 (연락처)" 형식의 User-Agent 를 요구한다 (없으면 막힐 수 있다)."""
    headers = {"User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Token {token}"
    return headers


def request_json(get, url, params, token, sleep, retries=RETRIES):
    for attempt in range(retries + 1):
        wait = 2 ** attempt
        try:
            resp = get(url, params=params, headers=_headers(token), timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            if attempt < retries:
                sleep(wait)
                continue
            raise FetchError(f"ListenBrainz 에 연결하지 못했어요 ({type(e).__name__}). 인터넷 연결을 확인해 주세요.")
        headers = getattr(resp, "headers", {}) or {}
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt < retries:
                try:
                    wait = max(wait, int(headers.get("X-RateLimit-Reset-In", 0)) + 1)
                except ValueError:
                    pass
                sleep(wait)
                continue
            raise FetchError(f"ListenBrainz 가 응답하지 않아요 (HTTP {resp.status_code}). 잠시 뒤에 다시 시도해 주세요.")
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code == 401:
            raise FetchError("ListenBrainz 토큰이 올바르지 않아요. listenbrainz.org 설정의 사용자 토큰을 확인해 주세요.")
        if resp.status_code == 404:
            raise FetchError("ListenBrainz 에서 이 유저를 찾지 못했어요. 유저네임을 확인해 주세요.")
        if resp.status_code != 200 or not isinstance(data, (dict, list)):
            message = data.get("error") if isinstance(data, dict) else None
            raise FetchError(f"ListenBrainz 응답 오류 (HTTP {resp.status_code}){': ' + str(message) if message else ''}")
        try:                                      # 요청 한도를 다 쓰면 초기화될 때까지 쉰다
            if int(headers.get("X-RateLimit-Remaining", 1)) <= 0:
                sleep(int(headers.get("X-RateLimit-Reset-In", 1)) + 1)
        except ValueError:
            pass
        return data
    raise FetchError("ListenBrainz 요청이 계속 실패했어요.")    # 도달하지 않음


def resolve_username(get, token, username, sleep):
    if username:
        return username
    if not token:
        raise FetchError("LISTENBRAINZ_TOKEN 이나 LISTENBRAINZ_USERNAME 을 설정해 주세요.")
    data = request_json(get, f"{API}/validate-token", {}, token, sleep)
    if not data.get("valid") or not data.get("user_name"):
        raise FetchError("ListenBrainz 토큰이 올바르지 않아요. listenbrainz.org 설정의 사용자 토큰을 확인해 주세요.")
    return data["user_name"]


def listen_to_row(listen):
    md = listen.get("track_metadata") or {}
    uts = int(listen["listened_at"])
    return {
        "uts": str(uts),
        "utc_time": datetime.fromtimestamp(uts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "artist": md.get("artist_name") or "",
        "album": md.get("release_name") or "",
        "track": md.get("track_name") or "",
        "source": SOURCE,
    }


def fetch_listens(get, username, token, start_uts, until_uts, sleep, progress=None):
    """start_uts 초과 ~ until_uts 이하의 청취를 최신순으로 모두 받는다 (max_ts 로 거슬러 올라가며)."""
    url = f"{API}/user/{username}/listens"
    cursor = until_uts + 1                       # max_ts 는 "이 시각 미만"
    out, seen, pages = [], set(), 0
    while True:
        data = request_json(get, url, {"max_ts": cursor, "count": PAGE_COUNT}, token, sleep)
        listens = (data.get("payload") or {}).get("listens") or []
        pages += 1
        if progress:
            progress(pages)
        if not listens:
            break
        reached_start = False
        for li in listens:
            ts = li.get("listened_at")
            if not isinstance(ts, int):
                continue
            if start_uts is not None and ts <= start_uts:
                reached_start = True
                continue
            lid = listen_id(ts, li.get("recording_msid"))
            if lid not in seen:
                seen.add(lid)
                out.append(li)
        oldest = min((li["listened_at"] for li in listens if isinstance(li.get("listened_at"), int)), default=None)
        if reached_start or oldest is None:
            break
        # 다음 요청은 가장 오래된 초까지 포함해서 (같은 초의 청취가 페이지 경계에서 나뉘어도 빠지지 않게, 중복은 seen 으로 거른다)
        nxt = oldest + 1
        cursor = nxt if nxt < cursor else oldest      # 한 초에 청취가 한 페이지보다 많으면 그 초를 넘긴다 (무한 반복 방지)
    return out, pages


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def run(csv_path, token=None, username=None, get=requests.get, sleep=time.sleep, now=time.time,
        since_uts=None, overlap_days=OVERLAP_DAYS, progress=None):
    csv_path = Path(csv_path)
    header, existing = read_existing(csv_path)
    watermark = last_uts(existing, (SOURCE,)) or last_uts(existing, BASELINE_SOURCES)
    start = since_uts if since_uts is not None else (watermark - overlap_days * 86400 if watermark else None)
    until = int(now())
    ledger_path = csv_path.parent / LEDGER_NAME
    ledger = read_ledger(ledger_path)
    result = {"ok": False, "source": "listenbrainz", "added": 0, "saved": False, "backup": None, "requests": 0,
              "received": 0, "skipped_known": 0, "watermark_uts": watermark, "start_uts": start, "until_uts": until,
              "file": csv_path.name, "user": None, "error": None}
    try:
        user = resolve_username(get, token, username, sleep)
        result["user"] = user
        listens, pages = fetch_listens(get, user, token, start, until, sleep, progress)
    except FetchError as e:
        result["error"] = str(e)
        return result
    result["requests"], result["received"] = pages, len(listens)

    have_ids = {listen_id(r["listened_at"], r.get("recording_msid")) for r in ledger if str(r.get("listened_at", "")).isdigit()}
    have_plays = known_play_keys(existing, csv_path.parent)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_rows, new_ledger = [], []
    for li in sorted(listens, key=lambda x: x["listened_at"]):
        lid = listen_id(li["listened_at"], li.get("recording_msid"))
        if lid in have_ids:
            result["skipped_known"] += 1
            continue
        row = listen_to_row(li)
        pk = play_key(row["uts"], row["track"])
        status = "matched_existing" if pk in have_plays else "added"
        if status == "added":
            new_rows.append(row)
            have_plays.add(pk)
        else:
            result["skipped_known"] += 1
        have_ids.add(lid)
        new_ledger.append({"listened_at": row["uts"], "recording_msid": li.get("recording_msid") or "",
                           "artist": row["artist"], "track": row["track"], "status": status, "fetched_at": now_str})

    if new_rows:
        if csv_path.exists():
            result["backup"] = make_backup(csv_path, "listenbrainz").name
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        write_csv_atomic(csv_path, header, sorted(new_rows + existing, key=_sort_key))
        result["saved"] = True
        result["added"] = len(new_rows)
    if new_ledger:                                  # CSV 다음에 쓴다: 사이에 멈춰도 같은 초+곡명 비교가 중복을 막는다
        write_csv_atomic(ledger_path, LEDGER_FIELDS, ledger + new_ledger)
    result["durations_saved"] = save_listen_durations(csv_path.parent, listens)
    result["ok"] = True
    return result


def save_listen_durations(data_dir, listens):
    """스크로블러가 함께 보낸 곡 길이(additional_info.duration_ms / duration)를 곡 길이 캐시(track_durations.json)에 넣는다.
    이미 길이를 아는 곡은 건드리지 않는다. 넣은 곡 수를 돌려준다."""
    try:
        from app.lastfm import durations as dur
    except ImportError:
        return 0
    found = {}
    for li in listens:
        md = li.get("track_metadata") or {}
        info = md.get("additional_info") or {}
        try:
            sec = round(int(info["duration_ms"]) / 1000) if info.get("duration_ms") else int(info.get("duration") or 0)
        except (TypeError, ValueError):
            continue
        if 10 <= sec <= 6 * 3600 and md.get("artist_name") and md.get("track_name"):
            found[dur.cache_key(md["artist_name"], md["track_name"])] = sec
    if not found:
        return 0
    path = Path(data_dir) / dur.CACHE_NAME
    cache = dur.load_cache(path)
    now, n = int(time.time()), 0
    for key, sec in found.items():
        if not (cache.get(key) or {}).get("sec"):
            cache[key] = {"sec": sec, "src": "listenbrainz", "tried": now, "mb": True}
            n += 1
    if n:
        dur.save_cache(path, cache)
    return n


def _day_uts(text):
    return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description="ListenBrainz 에서 새 청취 기록을 받아 CSV 에 더한다 (source=B)")
    ap.add_argument("--since", default=None, help="YYYY-MM-DD (UTC). 이 날짜부터 다시 훑는다 (기본: 마지막 기록 14일 전)")
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로 출력")
    args = ap.parse_args()

    csv_path = find_data_csv(DATA_DIR)
    token = (os.environ.get("LISTENBRAINZ_TOKEN") or "").strip() or None
    username = (os.environ.get("LISTENBRAINZ_USERNAME") or "").strip() or None
    if csv_path is None:
        from callData import env_username
        csv_path = DATA_DIR / f"{username or env_username() or 'listenbrainz'}_scrobbles.csv"

    def progress(pages):
        print(f"[progress] {pages}/{pages + 1}", file=sys.stderr, flush=True)    # 전체 수를 몰라 "하나 더 남음"으로 알린다

    result = run(csv_path, token=token, username=username, progress=progress,
                 since_uts=_day_uts(args.since) if args.since else None)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result["ok"]:
        print(f"완료 ({result['user']}): 새로 추가 {result['added']}개, 받은 청취 {result['received']}개, 이미 있던 것 {result['skipped_known']}개"
              + (f", 백업 {result['backup']}" if result["backup"] else ""))
    else:
        print(f"오류: {result['error']} (파일은 바꾸지 않았어요)", file=sys.stderr)
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    from csv_backup import argv_data_dir, data_lock
    with data_lock(argv_data_dir()):          # 다른 정리 작업·앱의 쓰기와 동시에 CSV 를 고치지 않게
        main()

# -*- coding: utf-8 -*-
"""
fill_from_listenbrainz.py

ListenBrainz 에 있는 내 청취 기록의 MusicBrainz 매핑으로 곡 길이·앨범 커버·아티스트 장르 태그·앨범 장르 태그를 채운다 (backend/app/listenbrainz_meta.py).
이름으로 검색하는 MusicBrainz 대체 경로(fill_durations.py, fill_artist_tags.py, 커버 조회)보다 먼저 돌면,
그 스크립트들은 여기서 못 채운 것만 찾으면 된다.

  - 처음에는 청취 기록 전체를 훑는다 (1,000개씩, 4만 개면 요청 40여 번). 다음부터는 지난번 훑은 시각의 30일 전부터만 본다.
    ListenBrainz 는 청취를 받은 뒤 시간이 좀 지나서 매핑을 붙이므로, 오래된 청취에 새로 붙은 매핑까지 보려면 --full.
  - 이미 아는 값(곡 길이, 커버가 있는 앨범, 태그 캐시가 있는 아티스트)은 건드리지 않는다.
  - 받기에 실패하면 아무것도 쓰지 않고, 채우는 도중 실패하면 그때까지 채운 것은 남긴다 (다음 실행이 나머지를 한다).

설정 (.env): LISTENBRAINZ_TOKEN 또는 LISTENBRAINZ_USERNAME (둘 다 없으면 아무것도 하지 않고 끝난다)

사용법
------
    python3 scripts/fill_from_listenbrainz.py
    python3 scripts/fill_from_listenbrainz.py --full     # 전체 기록을 다시 훑기
    python3 scripts/fill_from_listenbrainz.py --json     # 마지막 줄에 결과 JSON
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(ROOT / "backend"))
from fetch_listenbrainz import FetchError, fetch_listens, request_json, resolve_username  # noqa: E402

from app import listenbrainz_meta as lbm  # noqa: E402

DATA_DIR = ROOT / "data"
STATE_NAME = "listenbrainz_meta_state.json"
RESCAN_DAYS = 30


def load_state(data_dir) -> dict:
    try:
        return json.loads((Path(data_dir) / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(data_dir, state) -> None:
    path = Path(data_dir) / STATE_NAME
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(path)


def make_request(token, get=requests.get, post=requests.post, sleep=time.sleep):
    """listenbrainz_meta 가 쓰는 request(method, url, payload). 재시도·속도 제한은 fetch_listenbrainz 와 같다."""
    def _post(url, params=None, headers=None, timeout=None):
        return post(url, json=params, headers=headers, timeout=timeout)

    def request(method, url, payload):
        return request_json(_post if method == "POST" else get, url, payload, token, sleep)
    return request


def run(data_dir, token=None, username=None, full=False, get=requests.get, post=requests.post, sleep=time.sleep, now=time.time):
    data_dir = Path(data_dir)
    result = {"ok": False, "skipped": None, "listens": 0, "mapped": 0, "rejected": 0, "unmapped": 0,
              "durations": 0, "covers": 0, "tags": 0, "album_tags": 0, "full": False, "error": None}
    if not token and not username:
        result.update(ok=True, skipped="ListenBrainz 설정 없음")
        return result
    state = load_state(data_dir)
    scanned = state.get("scanned_until")
    start = None if full or not scanned else int(scanned) - RESCAN_DAYS * 86400
    result["full"] = start is None
    until = int(now())
    try:
        user = resolve_username(get, token, username, sleep)
        listens, _ = fetch_listens(get, user, token, start, until, sleep)
    except FetchError as e:
        result["error"] = str(e)
        return result
    collected = lbm.collect(listens)
    result.update(listens=len(listens), mapped=collected.mapped, rejected=collected.rejected, unmapped=collected.unmapped)

    request = make_request(token, get, post, sleep)
    for key, step in (("durations", lambda: lbm.fill_durations(data_dir, collected, request, until)),
                      ("covers", lambda: lbm.fill_covers(collected, request)),
                      ("tags", lambda: lbm.fill_tags(collected, request)),
                      ("album_tags", lambda: lbm.fill_album_tags(collected, request))):
        try:
            result[key] = step()
        except FetchError as e:                  # 한 단계가 실패해도 다음 단계는 해 본다. 훑은 시각은 저장하지 않는다 (다음에 다시)
            result["error"] = f"{key}: {e}"
    if not result["error"]:
        save_state(data_dir, {"scanned_until": until})
    result["ok"] = not result["error"]
    return result


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description="ListenBrainz 매핑으로 곡 길이·앨범 커버·장르 태그 채우기")
    ap.add_argument("--data-dir", default=str(DATA_DIR))
    ap.add_argument("--full", action="store_true", help="청취 기록 전체를 다시 훑는다")
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로 출력")
    args = ap.parse_args()
    token = (os.environ.get("LISTENBRAINZ_TOKEN") or "").strip() or None
    username = (os.environ.get("LISTENBRAINZ_USERNAME") or "").strip() or None
    result = run(args.data_dir, token=token, username=username, full=args.full)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result["skipped"]:
        print(f"건너뜀: {result['skipped']}")
    else:
        print(f"청취 {result['listens']}개 (매핑 확인 {result['mapped']}, 이름이 안 맞아 버림 {result['rejected']}, 매핑 없음 {result['unmapped']})")
        print(f"채움: 곡 길이 {result['durations']}곡, 앨범 커버 {result['covers']}장, 아티스트 태그 {result['tags']}명, 앨범 태그 {result['album_tags']}장")
        if result["error"]:
            print(f"오류: {result['error']} (채운 것은 저장했어요. 다시 실행하면 나머지를 합니다)", file=sys.stderr)
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()

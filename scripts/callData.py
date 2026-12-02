# -*- coding: utf-8 -*-
"""
callData.py

Last.fm(user.getrecenttracks)에서 새 스크로블을 받아 data/<유저네임>_scrobbles.csv 에 source="L" 행으로 더한다.

안전 규칙
---------
  - 어디서부터 받을지는 **Last.fm(L) 행**의 마지막 시각으로 정한다. Apple(A)·로컬 재생(M) 행이 더 늦은 시각에 있어도
    그 사이의 Last.fm 기록을 건너뛰지 않는다.
  - 받을 범위를 시작 시각(to)으로 고정하고, **오래된 페이지부터** 받는다. 중간에 저장(체크포인트)할 때는
    "그때까지 받은 것보다 오래된 기록"이 빠짐없이 들어 있으므로, 실패하거나 시간이 초과돼도 다음 실행이
    저장된 곳 바로 뒤부터 이어 받는다. (예전에는 최신 페이지부터 받다가 중간에 멈추면 과거 페이지가 영영 빠졌다.)
  - 체크포인트에서는 마지막 초(second)에 찍힌 행은 저장하지 않고 다음 체크포인트로 미룬다. 같은 초의 기록이
    페이지 경계에서 나뉘어도 이어 받을 때 빠지지 않게 하기 위해서다.
  - 일시적인 오류(네트워크, HTTP 5xx/429, Last.fm 오류 8·11·16·29)는 기다렸다가 다시 시도한다. 잘못된 API 키,
    없는 유저, 비공개 프로필 같은 오류는 이유를 알리고 종료 코드 1로 끝낸다 ("새 기록 없음"으로 처리하지 않는다).
  - 파일은 임시 파일에 쓴 뒤 교체한다(원자적 쓰기). 처음 쓰기 전에 백업(.bak_fetch_*.gz)을 만든다.
    기존 열 순서와 추가 열은 그대로 둔다.
  - 이미 있는 행(uts+artist+track이 같은 행)과 전처리가 지운 행(data/preprocess_removed.csv)은 다시 넣지 않는다.

사용법
------
    python3 scripts/callData.py                # .env 의 LASTFM_USERNAME (옛 이름 USERNAME)
    python3 scripts/callData.py <유저네임>
    python3 scripts/callData.py --json         # 마지막 줄에 결과를 JSON 한 줄로 (앱이 읽는 용도)

종료 코드: 0 = 성공(새 기록이 없어도 성공), 1 = 오류 (받은 만큼은 저장됐을 수 있다. JSON 의 saved/added 참고).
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
from csv_backup import make_backup  # noqa: E402
from preprocess import write_csv_atomic  # noqa: E402

ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
BASE_URL = "https://ws.audioscrobbler.com/2.0/"
FIELDS = ["uts", "utc_time", "artist", "album", "track", "source"]
PAGE_LIMIT = 200              # Last.fm 이 허용하는 최대 페이지 크기
CHECKPOINT_PAGES = 25         # 이 페이지 수마다 중간 저장 (약 5천 행)
RETRIES = 4                   # 일시적 오류 때 다시 시도하는 횟수 (기다림: 1, 2, 4, 8초)
PAGE_PAUSE = 0.2              # 페이지 사이 쉬는 시간 (Last.fm 권장: 초당 5회 이하)
REQUEST_TIMEOUT = 15

RETRYABLE_LASTFM = {8, 11, 16, 29}
LASTFM_ERRORS = {
    6: "Last.fm 에서 이 유저를 찾지 못했어요. 설정의 유저네임을 확인해 주세요.",
    10: "Last.fm API 키가 올바르지 않아요. 설정의 API 키를 확인해 주세요.",
    17: "Last.fm 프로필의 청취 기록이 비공개라 받을 수 없어요. Last.fm 설정 → 개인정보에서 '최근 들은 음악 숨기기'를 꺼 주세요.",
    26: "이 Last.fm API 키는 정지됐어요. 새 키를 발급받아 설정에 넣어 주세요.",
    29: "Last.fm 요청 한도를 넘었어요. 몇 분 뒤에 다시 시도해 주세요.",
    33: "Last.fm 이 2026-12-01부터 API 사용에 Pro 구독을 요구해요. 이 API 키를 만든 계정에 Last.fm Pro 가 있어야 기록을 받을 수 있어요.",
}


class FetchError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# 파일
# ---------------------------------------------------------------------------

def read_existing(path):
    """(header, rows). 파일이 없으면 기본 열과 빈 목록."""
    if not path.exists():
        return list(FIELDS), []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    header += [c for c in FIELDS if c not in header]
    return header, rows


def last_lastfm_uts(rows):
    """Last.fm(L) 행의 가장 늦은 uts. source 가 비어 있는 옛 행도 L 로 본다. 없으면 None."""
    best = None
    for r in rows:
        if (r.get("source") or "L") != "L":
            continue
        u = str(r.get("uts") or "").strip()
        if u.isdigit() and (best is None or int(u) > best):
            best = int(u)
    return best


def row_key(r):
    return (str(r.get("uts", "")).strip(), r.get("artist", "") or "", r.get("track", "") or "")


def removed_keys(data_dir):
    """전처리가 지운 행의 키. 같은 기록을 다시 받아도 되살리지 않는다 (되살리기는 preprocess 가 따로 한다)."""
    path = Path(data_dir) / "preprocess_removed.csv"
    if not path.exists():
        return set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {row_key(r) for r in csv.DictReader(f)}


def _sort_key(r):
    u = str(r.get("uts", "")).strip()
    return (0, -int(u)) if u.isdigit() else (1, 0)


# ---------------------------------------------------------------------------
# Last.fm
# ---------------------------------------------------------------------------

def request_page(get, params, page, sleep, retries=RETRIES):
    """한 페이지의 JSON. 일시적 오류는 다시 시도하고, 그 밖의 오류는 FetchError."""
    for attempt in range(retries + 1):
        wait = 2 ** attempt
        try:
            resp = get(BASE_URL, params={**params, "page": page}, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            if attempt < retries:
                sleep(wait)
                continue
            raise FetchError(f"Last.fm 에 연결하지 못했어요 ({type(e).__name__}). 인터넷 연결을 확인해 주세요.")
        try:
            data = resp.json()
        except ValueError:
            data = None
        if isinstance(data, dict) and "error" in data:
            try:
                code = int(data["error"])
            except (TypeError, ValueError):
                code = None
            if code in RETRYABLE_LASTFM and attempt < retries:
                sleep(wait)
                continue
            message = LASTFM_ERRORS.get(code) or f"Last.fm 오류 {code}: {data.get('message', '')}".strip()
            raise FetchError(message, code)
        if resp.status_code != 200 or not isinstance(data, dict):
            if (resp.status_code >= 500 or resp.status_code == 429 or data is None) and attempt < retries:
                sleep(wait)
                continue
            raise FetchError(f"Last.fm 응답을 읽지 못했어요 (HTTP {resp.status_code}).")
        if "recenttracks" not in data:
            raise FetchError("Last.fm 응답 형식이 예상과 달라요 (recenttracks 없음).")
        return data
    raise FetchError("Last.fm 요청이 계속 실패했어요.")       # 도달하지 않음


def parse_tracks(data):
    """페이지 JSON → 스크로블 행 목록 (지금 재생 중인 곡은 시각이 없으므로 뺀다)."""
    tracks = data.get("recenttracks", {}).get("track", [])
    if isinstance(tracks, dict):
        tracks = [tracks]
    out = []
    for t in tracks:
        if (t.get("@attr") or {}).get("nowplaying"):
            continue
        uts = str((t.get("date") or {}).get("uts", "")).strip()
        if not uts.isdigit():
            continue
        out.append({
            "uts": uts,
            "utc_time": datetime.fromtimestamp(int(uts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "artist": (t.get("artist") or {}).get("#text", "") or "",
            "album": (t.get("album") or {}).get("#text", "") or "",
            "track": t.get("name", "") or "",
            "source": "L",
        })
    return out


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def run(username, api_key, csv_path, get=requests.get, sleep=time.sleep, now=time.time,
        checkpoint_pages=CHECKPOINT_PAGES, progress=None, pause=PAGE_PAUSE):
    """새 스크로블을 받아 csv_path 에 더한다. 결과 dict 를 돌려준다 (오류도 dict 의 error 로)."""
    csv_path = Path(csv_path)
    header, existing = read_existing(csv_path)
    since = last_lastfm_uts(existing)
    until = int(now())
    have = {row_key(r) for r in existing} | removed_keys(csv_path.parent)

    result = {"ok": False, "added": 0, "saved": False, "backup": None, "pages": 0, "pages_done": 0,
              "total_reported": 0, "skipped_known": 0, "since_uts": since, "until_uts": until,
              "file": csv_path.name, "error": None, "error_code": None}
    pending = {}            # 아직 저장하지 않은 새 행 (키 -> 행)
    saved_rows = []         # 이번 실행에서 이미 저장한 새 행

    def save(rows):
        if not rows:
            return
        if not result["saved"] and csv_path.exists():
            result["backup"] = make_backup(csv_path, "fetch").name
        saved_rows.extend(rows)
        combined = sorted(saved_rows + existing, key=_sort_key)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        write_csv_atomic(csv_path, header, combined)
        result["saved"] = True
        result["added"] = len(saved_rows)

    def checkpoint(final):
        """pending 을 저장한다. 끝이 아니면 가장 늦은 초의 행은 다음 페이지에 같은 초의 행이 더 있을 수 있어 남겨 둔다."""
        if not pending:
            return
        if final:
            rows, keep = list(pending.values()), {}
        else:
            latest = max(int(k[0]) for k in pending)
            rows = [r for k, r in pending.items() if int(k[0]) < latest]
            keep = {k: r for k, r in pending.items() if int(k[0]) == latest}
        save(rows)
        pending.clear()
        pending.update(keep)

    params = {"method": "user.getrecenttracks", "user": username, "api_key": api_key,
              "format": "json", "limit": PAGE_LIMIT, "to": until}
    if since is not None:
        params["from"] = since + 1
    try:
        first = request_page(get, params, 1, sleep)
        attr = first["recenttracks"].get("@attr") or {}
        total_pages = int(attr.get("totalPages") or 0)
        result["total_reported"] = int(attr.get("total") or 0)
        result["pages"] = total_pages
        if result["total_reported"] == 0 or total_pages == 0:
            result["ok"] = True
            return result
        # 오래된 페이지(마지막 페이지)부터 받는다. 범위를 to 로 고정해서 받는 동안 새 기록이 생겨도 페이지가 밀리지 않는다.
        for done, page in enumerate(range(total_pages, 0, -1), 1):
            data = first if page == 1 else request_page(get, params, page, sleep)
            for r in parse_tracks(data):
                k = row_key(r)
                if k in have:
                    result["skipped_known"] += 1
                    continue
                have.add(k)
                pending[k] = r
            result["pages_done"] = done
            if progress:
                progress(done, total_pages)
            if done % checkpoint_pages == 0:
                checkpoint(final=False)
            if page != 1 and pause:
                sleep(pause)
        checkpoint(final=True)
        result["ok"] = True
    except FetchError as e:
        checkpoint(final=False)            # 실패한 페이지 앞까지 받은 것은 저장 (다음 실행이 그 뒤부터 이어 받는다)
        result["error"], result["error_code"] = str(e), e.code
    return result


def env_username():
    """.env 파일의 LASTFM_USERNAME(옛 이름 USERNAME). OS 의 USERNAME(Windows 로그인 이름)은 읽지 않는다."""
    from dotenv import dotenv_values
    values = dotenv_values(ROOT / ".env") if (ROOT / ".env").exists() else {}
    name = values.get("LASTFM_USERNAME") or values.get("USERNAME") or os.environ.get("LASTFM_USERNAME") or ""
    return name.strip() or None


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description="Last.fm 에서 새 스크로블을 받아 CSV 에 더한다")
    ap.add_argument("username", nargs="?", default=None)
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로 출력")
    args = ap.parse_args()

    def finish(result, code):
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        sys.exit(code)

    api_key = os.environ.get("LASTFM_API_KEY")
    username = args.username or env_username()
    if not api_key or not username:
        missing = "LASTFM_API_KEY" if not api_key else "LASTFM_USERNAME"
        msg = f"{missing}가 설정되지 않았어요. 앱의 데이터 구역 → 설정 또는 .env 파일을 확인해 주세요."
        print(msg, file=sys.stderr)
        finish({"ok": False, "added": 0, "saved": False, "error": msg, "error_code": None}, 1)

    from preprocess import find_data_csv           # 이미 쓰는 데이터 파일이 있으면 거기에 (유저네임을 바꿔도 새 파일을 만들지 않는다)
    csv_path = find_data_csv(DATA_DIR) or DATA_DIR / f"{username}_scrobbles.csv"

    def progress(done, total):
        print(f"[progress] {done}/{total}", file=sys.stderr, flush=True)   # 서버가 읽어 화면의 진행률 막대에 쓴다

    if not args.json:
        since = last_lastfm_uts(read_existing(csv_path)[1])
        print(f"마지막 Last.fm 기록: {datetime.fromtimestamp(since, tz=timezone.utc):%Y-%m-%d %H:%M:%S} UTC" if since
              else "기존 Last.fm 기록이 없어 전체를 받습니다.")
    result = run(username, api_key, csv_path, progress=progress)

    if not args.json:
        if result["ok"]:
            print(f"완료: 새로 추가 {result['added']}개 (Last.fm 이 알려 준 새 기록 {result['total_reported']}개, "
                  f"이미 있던 것 {result['skipped_known']}개)" + (f", 백업 {result['backup']}" if result["backup"] else ""))
        else:
            print(f"오류: {result['error']}", file=sys.stderr)
            if result["saved"]:
                print(f"받은 {result['added']}개는 저장했어요. 다시 실행하면 이어서 받습니다.", file=sys.stderr)
    finish(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    from csv_backup import argv_data_dir, data_lock
    with data_lock(argv_data_dir()):          # 다른 정리 작업·앱의 쓰기와 동시에 CSV 를 고치지 않게
        main()

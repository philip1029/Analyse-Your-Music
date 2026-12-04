"""곡 30초 미리듣기 주소: Deezer 공개 검색 API(키 불필요)에서 가져온다 (Replay 배경 음악용).

판정은 규칙 기반이다: 검색 결과 중 곡 제목과 아티스트 이름이 정규화해서 **같은 것만** 쓰고, 비슷한 다른 곡을 고르지 않는다.
같은 곡의 다른 버전(Instrumental·Live·Remix·TV Ver. 등 꼬리표가 한쪽에만 있는 것)도 쓰지 않는다 (리마스터 표기 차이만 같은 녹음으로 본다).
여러 개가 맞으면 내 앨범과 같은 앨범 → 인기(rank) 순. 못 찾으면 None (추측하지 않는다). 미리듣기 주소에는 만료 시각이 들어 있어서, 곡 id 만 오래 두고 주소는 REFRESH_SECONDS 뒤에 다시 받는다.
"""

import hashlib
import json
import re
import threading
import time
import unicodedata
from pathlib import Path

import requests

SEARCH_URL = "https://api.deezer.com/search"
TRACK_URL = "https://api.deezer.com/track/{id}"
CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "cache" / "track_previews"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

VERSION = 2                           # 고르는 규칙을 바꾸면 올린다 (옛 규칙으로 고른 캐시는 버린다)
REFRESH_SECONDS = 2 * 3600            # 미리듣기 주소는 서명이 있어 금방 만료된다: 이 시간이 지나면 곡 id 로 새 주소를 받는다
MISS_RETRY_SECONDS = 7 * 24 * 3600    # 못 찾은 결과는 이 기간 동안 다시 찾지 않는다
_api_lock = threading.Lock()


def _key(text: str) -> str:
    """대소문자·띄어쓰기·구두점 차이를 무시하는 비교 키."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").lower())


def _base_title(title: str) -> str:
    """꼬리표를 뗀 제목: '곡 (Remastered 2011)', '곡 - Live', '곡 [Off Vocal]' → '곡'."""
    out = re.sub(r"\s*[\(\[（].*$", "", title or "")
    out = re.sub(r"\s+-\s+.*$", "", out)
    return out.strip() or (title or "").strip()


def _cache_path(artist: str, track: str) -> Path:
    raw = f"{artist.strip().lower()}\t{track.strip().lower()}"
    return CACHE_DIR / f"{hashlib.sha1(raw.encode('utf-8')).hexdigest()}.json"


def _tail(title: str) -> str:
    """제목에서 꼬리표만: '곡 (Live 2008)' → '(Live 2008)'. 리마스터 표기는 같은 녹음이라 비워 둔다."""
    base = _base_title(title)
    tail = (title or "").strip()[len(base):] if (title or "").strip().startswith(base) else ""
    return "" if "remaster" in tail.lower() else _key(tail)


def _same_recording(mine: str, theirs: str) -> bool:
    return _key(_base_title(mine)) == _key(_base_title(theirs)) and _tail(mine) == _tail(theirs)


def _pick(artist: str, track: str, results: list[dict], album: str = "") -> dict | None:
    """결과 중 아티스트 이름이 같고 같은 녹음(제목 + 버전 꼬리표)인 곡. 미리듣기 주소가 없는 곡은 건너뛴다.
    여럿이면 내 앨범과 앨범 이름이 같은 것 → 인기(rank) 높은 것."""
    want_artist, want_album = _key(artist), _key(album)
    good = [r for r in results
            if r.get("preview") and _key((r.get("artist") or {}).get("name", "")) == want_artist and _same_recording(track, r.get("title", ""))]
    if not good:
        return None
    good.sort(key=lambda r: (bool(want_album) and _key((r.get("album") or {}).get("title", "")) == want_album, r.get("rank", 0)), reverse=True)
    return good[0]


def _search(artist: str, track: str, album: str = "") -> list[dict] | None:
    """Deezer 곡 검색 (정확한 필드 검색 → 안 나오면 일반 검색). 일시적 실패면 None."""
    for q in (f'artist:"{artist}" track:"{_base_title(track)}"', f"{artist} {_base_title(track)}"):
        try:
            data = requests.get(SEARCH_URL, params={"q": q, "limit": 10}, timeout=10).json()
        except Exception:
            return None
        if "error" in data or "data" not in data:        # 요청 한도 초과 등
            return None
        time.sleep(0.2)
        hit = _pick(artist, track, data["data"], album)
        if hit:
            return [hit]
    return []


def _write(path: Path, entry: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def get_track_preview(artist: str, track: str, album: str = "") -> dict:
    """{"url": 30초 mp3 주소 | None, "cached": bool}. 일시적 실패(네트워크·한도)는 캐시하지 않는다."""
    artist, track = (artist or "").strip(), (track or "").strip()
    if not artist or not track:
        return {"url": None, "cached": False}
    path = _cache_path(artist, track)
    entry = None
    if path.exists():
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entry = None
        if entry and entry.get("v") != VERSION:
            entry = None
    now = time.time()
    if entry:
        if entry.get("id") and now - entry.get("url_at", 0) < REFRESH_SECONDS:
            return {"url": entry.get("url"), "cached": True}
        if not entry.get("id") and now - entry.get("fetched_at", 0) < MISS_RETRY_SECONDS:
            return {"url": None, "cached": True}

    with _api_lock:
        if entry and entry.get("id"):                      # 곡은 이미 찾았고 주소만 만료됐다
            try:
                data = requests.get(TRACK_URL.format(id=entry["id"]), timeout=10).json()
            except Exception:
                return {"url": None, "cached": False}
            if "error" not in data and data.get("preview"):
                _write(path, {**entry, "url": data["preview"], "url_at": int(now)})
                return {"url": data["preview"], "cached": False}
            return {"url": None, "cached": False}
        hits = _search(artist, track, (album or "").strip())
    if hits is None:
        return {"url": None, "cached": False}
    if not hits:
        _write(path, {"v": VERSION, "artist": artist, "track": track, "id": None, "url": None, "fetched_at": int(now)})
        return {"url": None, "cached": False}
    hit = hits[0]
    _write(path, {"v": VERSION, "artist": artist, "track": track, "id": hit["id"], "url": hit["preview"], "url_at": int(now), "fetched_at": int(now)})
    return {"url": hit["preview"], "cached": False}

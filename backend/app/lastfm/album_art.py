import hashlib
import json
import threading
import time
from pathlib import Path

import requests

BASE_URL = "http://ws.audioscrobbler.com/2.0/"
CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "cache" / "albums"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Last.fm이 "커버 없음"일 때 돌려주는 회색 기본 이미지의 해시 (이미지 필드가 빈 문자열인 경우가 대부분이지만 대비)
PLACEHOLDER_HASH = "2a96cbd8b46e442fc41c2b86b821562f"
# 커버를 못 찾은 결과도 캐시에 남기되, 나중에 Last.fm에 등록될 수 있으니 이 기간이 지나면 다시 시도한다
MISS_RETRY_SECONDS = 7 * 24 * 3600
# 큰 이미지부터 고른다 (extralarge/mega = 300x300)
SIZE_PREFERENCE = ("extralarge", "mega", "large", "medium", "small")
# 일시적 오류(요청 한도 초과 등)라서 "없음"으로 캐시하면 안 되는 Last.fm 오류 코드
TRANSIENT_ERROR_CODES = {8, 11, 16, 29}
UNAVAILABLE_CODES = {10, 26, 33}         # 잘못된 키 / 정지된 키 / Pro 필요(2026-12-01~): 커버가 없는 게 아니다
LASTFM_PAUSE = 3600                      # 위 오류를 받으면 이 시간 동안 Last.fm 을 부르지 않는다
_lastfm_paused_until = [0.0]

_api_lock = threading.Lock()


def _cache_path(artist: str, album: str) -> Path:
    # 일본어·중국어 이름도 구별되도록 이름 자체가 아니라 해시로 파일명을 만든다
    key = f"{artist.strip().lower()}\x00{album.strip().lower()}"
    return CACHE_DIR / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.json"


def _pick_image(images: list[dict]) -> str | None:
    by_size = {img.get("size", ""): img.get("#text", "") for img in images or []}
    for size in SIZE_PREFERENCE:
        url = by_size.get(size, "")
        if url and PLACEHOLDER_HASH not in url:
            return url
    return None


def cached_state(artist: str, album: str) -> str | None:
    """네트워크 없이 캐시만 본다: "hit"(커버 있음) / "miss"(찾았지만 없음) / None(아직 조회 안 함)."""
    if not (artist or "").strip() or not (album or "").strip():
        return None
    path = _cache_path(artist.strip(), album.strip())
    if not path.exists():
        return None
    try:
        return "hit" if json.loads(path.read_text(encoding="utf-8")).get("url") else "miss"
    except (OSError, ValueError):
        return None


def _save(path: Path, artist: str, album: str, url, src) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"artist": artist, "album": album, "url": url, "src": src, "fetched_at": int(time.time())},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _from_cover_art_archive(artist: str, album: str, path: Path, mb=None) -> dict:
    """MusicBrainz 에서 앨범(release group)을 찾아 Cover Art Archive 앞면 이미지를 쓴다. 일시적 오류면 캐시하지 않는다."""
    from app.album_years import album_variants
    from app.musicbrainz import MusicBrainz
    mb = mb or MusicBrainz()
    url = None
    for title in album_variants(album):          # "(Remaster 2022)", "- EP" 같은 꼬리표를 뗀 이름도 (발매연도 조회와 같은 규칙)
        st, url = mb.cover_url(artist, title)
        if st == "error":
            return {"url": None, "cached": False}
        if url:
            break
    _save(path, artist, album, url, "coverartarchive" if url else None)
    return {"url": url, "cached": False}


def _pinned_cover(artist: str, album: str, path: Path, mb=None) -> dict | None:
    """
    사용자가 MusicBrainz 앨범(release group)을 직접 지정한 앨범(data/rules/album_mbid.txt)이면 이름 검색을 건너뛰고 그 ID 의 커버를 쓴다.
    이미 이 ID 로 받아 둔 캐시가 있으면 그대로. 지정이 없거나 그 ID 에 커버가 없으면 None (원래 순서로 넘어간다). 일시적 오류면 캐시하지 않고 없음.
    """
    from app import album_mbid

    mbid = album_mbid.get(artist, album)
    if not mbid:
        return None
    src = f"{album_mbid.SRC}:{mbid}"
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if entry.get("src") == src and entry.get("url"):
            return {"url": entry["url"], "cached": True}
    except (OSError, ValueError):
        pass
    from app.musicbrainz import MusicBrainz
    st, url = (mb or MusicBrainz()).cover_url_for_id(mbid)
    if st == "error":
        return {"url": None, "cached": False}
    if not url:
        return None
    _save(path, artist, album, url, src)
    return {"url": url, "cached": False}


def get_album_art(artist: str, album: str, api_key: str | None = None, mb=None) -> dict:
    """
    앨범 커버 주소를 반환한다: {"url": str | None, "cached": bool}.
    디스크 캐시(backend/cache/albums) → Last.fm album.getInfo(키가 있고 쓸 수 있을 때) → MusicBrainz + Cover Art Archive.
    네트워크 오류·요청 한도 초과처럼 일시적인 실패는 캐시하지 않고, Last.fm 이 Pro 필요·잘못된 키로 거절하면
    "커버 없음"으로 저장하지 않고 Cover Art Archive 로 넘어간다.
    """
    artist, album = (artist or "").strip(), (album or "").strip()
    if not artist or not album:
        return {"url": None, "cached": False}

    path = _cache_path(artist, album)
    pinned = _pinned_cover(artist, album, path, mb)
    if pinned is not None:
        return pinned
    if path.exists():
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            if entry.get("url") or time.time() - entry.get("fetched_at", 0) < MISS_RETRY_SECONDS:
                return {"url": entry.get("url"), "cached": True}
        except (OSError, ValueError):
            pass  # 깨진 캐시 파일은 다시 받는다

    if not api_key or time.time() < _lastfm_paused_until[0]:
        return _from_cover_art_archive(artist, album, path, mb)

    params = {
        "method": "album.getInfo",
        "artist": artist,
        "album": album,
        "autocorrect": 1,
        "api_key": api_key,
        "format": "json",
    }
    with _api_lock:  # 한꺼번에 몰려도 Last.fm 에는 순서대로, 간격을 두고 요청한다
        try:
            data = requests.get(BASE_URL, params=params, timeout=10).json()
        except Exception:
            return {"url": None, "cached": False}
        time.sleep(0.2)

    if "error" in data and data["error"] in TRANSIENT_ERROR_CODES:
        return {"url": None, "cached": False}
    if data.get("error") in UNAVAILABLE_CODES:
        _lastfm_paused_until[0] = time.time() + LASTFM_PAUSE
        return _from_cover_art_archive(artist, album, path, mb)

    url = _pick_image(data.get("album", {}).get("image", []))
    if not url:                                   # Last.fm 에 커버가 없으면 Cover Art Archive 에서 한 번 더
        return _from_cover_art_archive(artist, album, path, mb)
    _save(path, artist, album, url, "lastfm")
    return {"url": url, "cached": False}

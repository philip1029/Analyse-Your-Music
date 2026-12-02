import os
import re
import json
import time
from pathlib import Path
import requests

from app import rules

BASE_URL = "http://ws.audioscrobbler.com/2.0/"
TRANSIENT_ERROR_CODES = {8, 11, 16, 29}     # 일시적 오류/서비스 오류/요청 한도: 캐시하면 안 된다
UNAVAILABLE_CODES = {10, 26, 33}            # 잘못된 키 / 정지된 키 / Pro 필요(2026-12-01~): 태그가 없는 게 아니다. MusicBrainz 로 넘어간다
LASTFM_PAUSE = 3600                         # 위 오류를 받으면 이 시간 동안 Last.fm 을 부르지 않는다
# 이 시각 전에 저장된 "태그 없음"(빈 목록)은 Last.fm 만 물어본 결과다. MusicBrainz 로 한 번 더 찾아본다 (2026-12-02 21:00 KST).
MB_FALLBACK_SINCE = 1796212800
_lastfm_paused_until = [0.0]
CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "cache" / "artists"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _slugify(artist_name: str) -> str:
    """아티스트명을 파일명으로 쓸 수 있게 변환한다."""
    import hashlib
    slug = artist_name.lower().strip()
    slug = re.sub(r"[^a-z0-9가-힣]+", "_", slug)
    slug = slug.strip("_")
    if not slug:
        # 일본어·중국어처럼 남는 글자가 없는 이름: 예전에는 모두 "unknown" 한 파일을 같이 써서 서로의 태그가 섞였다
        slug = "n_" + hashlib.sha1(artist_name.strip().encode("utf-8")).hexdigest()[:16]

    # app/analysis/taste.py의 _slugify와 동일한 규칙: 공동 크레딧 등으로 이름이 아주
    # 길면 파일명이 파일시스템 한도를 넘으므로 잘라내고 해시를 붙인다. 두 곳의 규칙이
    # 어긋나면 캐시 쓰기/읽기 경로가 서로 다른 파일을 보게 되므로 반드시 동일하게 유지할 것.
    if len(slug.encode("utf-8")) > 100:
        digest = hashlib.sha1(artist_name.encode("utf-8")).hexdigest()[:10]
        truncated = slug.encode("utf-8")[:80].decode("utf-8", errors="ignore").strip("_")
        slug = f"{truncated}_{digest}"

    return slug

ALIAS_FILE = rules.path("artist_aliases.txt")        # data/rules/ (사용자 규칙)


def load_artist_aliases() -> dict[str, str]:
    """
    data/rules/artist_aliases.txt를 읽어서 {원본이름: 교체이름} 딕셔너리로 반환.
    파일이 없거나 형식이 안 맞는 줄은 무시한다.
    """
    aliases: dict[str, str] = {}

    if not ALIAS_FILE.exists():
        return aliases

    with open(ALIAS_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "->" not in line:
                continue
            original, replacement = line.split("->", 1)
            aliases[original.strip()] = replacement.strip()

    return aliases


def resolve_artist_name(artist_name: str) -> str:
    """매핑 파일에 등록된 이름이면 교체된 이름을, 아니면 원본을 그대로 반환."""
    aliases = load_artist_aliases()
    return aliases.get(artist_name, artist_name)

def _cache_path(artist_name: str) -> Path:
    return CACHE_DIR / f"{_slugify(resolve_artist_name(artist_name))}.json"


def needs_fetch(artist_name: str) -> bool:
    """태그를 (다시) 찾아볼 아티스트인지: 캐시가 없거나, MusicBrainz 지원 전에 저장된 "태그 없음"."""
    path = _cache_path(artist_name)
    if not path.exists():
        return True
    try:
        return json.loads(path.read_text(encoding="utf-8")) == [] and path.stat().st_mtime < MB_FALLBACK_SINCE
    except (OSError, ValueError):
        return True


def _write_cache(path: Path, tags: list[dict]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(tags, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _musicbrainz_tags(name: str, path: Path, mb=None) -> list[dict]:
    """MusicBrainz 의 장르(없으면 태그)를 Last.fm 과 같은 0~100 척도로. 일시적 오류면 캐시하지 않는다."""
    from app.musicbrainz import MusicBrainz
    st, tags = (mb or MusicBrainz()).artist_tags(name)
    if st == "error":
        return []
    _write_cache(path, tags)
    return tags


def get_artist_top_tags(artist_name: str, api_key: str | None = None, mb=None) -> list[dict]:
    """
    아티스트의 top tags를 가져온다. 캐시 → Last.fm(키가 있고 쓸 수 있을 때) → MusicBrainz 순.
    반환 형식: [{"name": "shoegaze", "count": 100}, ...] (count 는 0~100)
    Last.fm 이 Pro 필요·잘못된 키로 거절하면 "태그 없음"으로 저장하지 않고 MusicBrainz 로 넘어간다.
    """
    resolved_name = resolve_artist_name(artist_name)
    cache_path = CACHE_DIR / f"{_slugify(resolved_name)}.json"

    if cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
        except (OSError, ValueError):
            cached = None
        if cached or (cached == [] and cache_path.stat().st_mtime >= MB_FALLBACK_SINCE):
            return cached
        return _musicbrainz_tags(resolved_name, cache_path, mb)     # 예전 Last.fm "태그 없음" → 한 번 더

    if not api_key or time.time() < _lastfm_paused_until[0]:
        return _musicbrainz_tags(resolved_name, cache_path, mb)

    params = {
        "method": "artist.gettoptags",
        "artist": resolved_name,
        "api_key": api_key,
        "format": "json",
    }

    try:
        response = requests.get(BASE_URL, params=params, timeout=10)
        data = response.json()
    except Exception:
        return []                                   # 네트워크 오류는 캐시하지 않는다 (다음에 다시 시도)

    # 요청 한도 초과·서비스 오류 같은 일시적 오류도 캐시하지 않는다.
    if data.get("error") in TRANSIENT_ERROR_CODES:
        time.sleep(1.0)
        return []
    if data.get("error") in UNAVAILABLE_CODES:
        _lastfm_paused_until[0] = time.time() + LASTFM_PAUSE
        return _musicbrainz_tags(resolved_name, cache_path, mb)

    tags = data.get("toptags", {}).get("tag", [])
    cleaned_tags = [
        {"name": t.get("name", ""), "count": int(t.get("count", 0))}
        for t in tags
        if t.get("name")
    ]
    time.sleep(0.2)
    if not cleaned_tags:                         # Last.fm 에 태그가 없으면 MusicBrainz 에서 한 번 더 찾는다
        return _musicbrainz_tags(resolved_name, cache_path, mb)
    _write_cache(cache_path, cleaned_tags)
    return cleaned_tags

def aliased_cache_files() -> list[Path]:
    """alias 파일에 등록된 아티스트들의 태그 캐시 파일 중 지금 있는 것 (원본 이름 기준, 교체된 이름 기준 둘 다). 지우지 않는다."""
    found: dict[str, Path] = {}
    for original_name, replacement_name in load_artist_aliases().items():
        for name in (original_name, replacement_name):
            cache_path = CACHE_DIR / f"{_slugify(name)}.json"
            if cache_path.exists():
                found[cache_path.name] = cache_path
    return list(found.values())


def invalidate_aliased_cache() -> list[str]:
    """
    alias 파일에 등록된 아티스트들의 캐시 파일을 전부 지운다 (원본·교체 이름 둘 다, 확실하게 재요청되도록).
    지워진 파일 이름 목록을 반환한다. 화면 버튼은 없고 scripts/invalidate_alias_cache.py 가 쓴다.
    """
    deleted = []
    for cache_path in aliased_cache_files():
        cache_path.unlink()
        deleted.append(cache_path.name)
    return deleted
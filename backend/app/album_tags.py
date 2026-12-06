"""
앨범(release group) 장르 태그 캐시 — 탑스터의 장르별 후보가 쓴다 (docs/topster-plan.md 12절).

ListenBrainz 메타데이터(`/1/metadata/release_group/?inc=tag` 의 `tag.release_group`)에서 받은 앨범 태그를 한 파일에 모아 둔다
(채우는 쪽은 listenbrainz_meta.fill_album_tags). 아티스트 태그 캐시(lastfm/client)와 달리 앨범마다 따로라서,
같은 아티스트의 라이브 앨범과 스튜디오 앨범이 다른 장르로 잡힌다.

캐시: backend/cache/album_tags.json — {"아티스트\t앨범"(정규화): {"tags": [{"name", "count"}], "src": "listenbrainz", "fetched_at"}}.
태그가 하나도 없다고 확인한 앨범은 tags 가 빈 목록이고, RETRY_EMPTY_DAYS 뒤에 다시 확인한다 (태그는 시간이 지나 붙는다).
캐시 키는 album_years.cache_key 와 같은 정규화 규칙이다. 읽는 쪽은 네트워크를 쓰지 않는다.
"""

import json
import os
import tempfile
from pathlib import Path

from app.lastfm.durations import norm

CACHE_PATH = Path(__file__).resolve().parent.parent / "cache" / "album_tags.json"
RETRY_EMPTY_DAYS = 30
TAG_LIMIT = 20


def cache_key(artist, album) -> str:
    return f"{norm(artist)}\t{norm(album)}"


def load_cache(path=CACHE_PATH) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8")).get("albums", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(albums: dict, path=CACHE_PATH) -> None:
    """임시 파일에 쓴 뒤 바꿔치기해서, 쓰다가 끊겨도 기존 캐시가 깨지지 않게 한다."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "albums": albums}, f, ensure_ascii=False)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def needs_fetch(entry: dict | None, now: float) -> bool:
    """캐시에 없거나, 태그 없음으로 적힌 지 RETRY_EMPTY_DAYS 가 지났으면 다시 받는다."""
    if entry is None:
        return True
    if entry.get("tags"):
        return False
    return now - float(entry.get("fetched_at") or 0) >= RETRY_EMPTY_DAYS * 86400


class AlbumTagLookup:
    """캐시 파일을 읽어 (아티스트, 앨범) -> 태그 목록. 파일이 바뀌면 다시 읽는다."""

    def __init__(self, path=CACHE_PATH):
        self.path = Path(path)
        self._sig = None
        self._albums: dict = {}

    def _refresh(self):
        try:
            sig = self.path.stat().st_mtime_ns
        except OSError:
            sig = None
        if sig != self._sig:
            self._sig = sig
            self._albums = load_cache(self.path)

    def get(self, artist, album) -> list[dict] | None:
        """None = 아직 확인 전, [] = 확인했는데 태그 없음. 아티스트를 병합해서 이름이 바뀐 앨범은 병합 전 이름의 캐시도 본다."""
        self._refresh()
        entry = self._albums.get(cache_key(artist, album))
        if entry is None and artist:
            from app.analysis.keys import merged_sources
            for old in merged_sources(artist):
                entry = self._albums.get(cache_key(old, album))
                if entry is not None:
                    break
        if entry is None:
            return None
        return [t for t in entry.get("tags") or [] if isinstance(t, dict) and t.get("name")]

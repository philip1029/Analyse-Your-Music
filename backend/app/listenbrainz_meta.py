"""
ListenBrainz 가 청취마다 붙여 주는 MusicBrainz 매핑(track_metadata.mbid_mapping)으로 곡 길이·앨범 커버·아티스트 장르를 채운다.

MusicBrainz 에서 이름으로 검색해 맞추는 것(app/musicbrainz.py)보다 정확하고 빠르다:
  - 매핑에 곡(recording)·아티스트·앨범(release group) MBID 가 이미 있어서 검색이 필요 없다.
  - ListenBrainz 메타데이터 API 는 MBID 를 한 번에 수십~백 개씩 받는다 (MusicBrainz 는 초당 1건).

매핑은 ListenBrainz 가 자동으로 붙인 것이라 틀릴 수 있다. 그래서 규칙으로 확인한 것만 쓴다:
  - 곡: 매핑된 곡 이름이 내 기록의 곡 이름과 같고(정규화, 길이를 바꾸지 않는 꼬리표는 떼고 비교), 아티스트 크레딧이 내 아티스트와 맞을 때.
  - 아티스트: 크레딧 이름이 내 아티스트 이름과 정규화해서 똑같을 때만 그 MBID. 여러 MBID 가 같은 표를 받으면 쓰지 않는다.
  - 앨범: 매핑된 release group 의 이름이 내 앨범 이름과 같을 때만 (리마스터·- EP 꼬리표는 떼고 비교, 발매연도 조회와 같은 규칙).
    한 앨범의 곡들이 서로 다른 release group 에 매핑되면 이름이 맞는 것 중 표가 가장 많은 것.

채우는 곳은 기존 캐시 그대로다 (이미 아는 값은 건드리지 않는다):
  - 곡 길이 → data/track_durations.json (src "listenbrainz-mb")
  - 앨범 커버 → backend/cache/albums (src "listenbrainz", Cover Art Archive 이미지 주소)
  - 장르 태그 → backend/cache/artists (MusicBrainz 장르가 있으면 장르, 없으면 태그를 0~100 척도로)
  - 앨범 장르 태그 → backend/cache/album_tags.json (release group 의 태그, 같은 규칙. app/album_tags.py)
"""

import time
from collections import Counter, defaultdict
from pathlib import Path

from app import album_tags
from app.album_years import album_variants
from app.lastfm import album_art, client
from app.lastfm import durations as dur
from app.musicbrainz import CAA, artist_matches, norm, scale_tags

API = "https://api.listenbrainz.org/1/"
RECORDING_BATCH = 100
RELEASE_GROUP_BATCH = 40           # GET 주소 길이 때문에 작게
ARTIST_BATCH = 40
COVER_SIZE = 500


class Collected:
    def __init__(self):
        self.recordings = defaultdict(Counter)    # 곡 길이 캐시 키 -> {recording mbid: 표}
        self.artists = defaultdict(Counter)       # 아티스트 이름(내 기록 표기) -> {artist mbid: 표}
        self.albums = defaultdict(Counter)        # (아티스트, 앨범) -> {release group mbid: 표}
        self.mapped = 0
        self.rejected = 0
        self.unmapped = 0


def _same_title(mine, mapped) -> bool:
    a = {norm(t) for t in dur.title_variants(mine or "")}
    b = {norm(t) for t in dur.title_variants(mapped or "")}
    return bool(a & b - {""})


def _credit_names(credits) -> list[str]:
    joined = "".join((c.get("artist_credit_name") or "") + (c.get("join_phrase") or "") for c in credits)
    return [n for n in [joined] + [c.get("artist_credit_name") or "" for c in credits] if n]


def collect(listens) -> Collected:
    """청취 목록에서 규칙으로 확인된 매핑만 모은다 (네트워크 없음)."""
    out = Collected()
    for li in listens:
        md = li.get("track_metadata") or {}
        m = md.get("mbid_mapping") or {}
        artist, track, album = (md.get("artist_name") or "").strip(), (md.get("track_name") or "").strip(), (md.get("release_name") or "").strip()
        if not artist or not track:
            continue
        if not m.get("recording_mbid"):
            out.unmapped += 1
            continue
        credits = m.get("artists") or []
        if not _same_title(track, m.get("recording_name")) or not any(artist_matches(artist, n) for n in _credit_names(credits)):
            out.rejected += 1
            continue
        out.mapped += 1
        out.recordings[dur.cache_key(artist, track)][m["recording_mbid"]] += 1
        for c in credits:
            if c.get("artist_mbid") and norm(c.get("artist_credit_name")) == norm(artist):
                out.artists[artist][c["artist_mbid"]] += 1
        if album and m.get("release_group_mbid"):
            out.albums[(artist, album)][m["release_group_mbid"]] += 1
    return out


def _winner(votes: Counter):
    """표가 가장 많은 하나. 1등이 둘 이상이면 None (어느 쪽인지 모른다)."""
    top = votes.most_common(2)
    if not top or (len(top) > 1 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def _chunks(items, size):
    items = list(items)
    for i in range(0, len(items), size):
        yield items[i:i + size]


# ---------------------------------------------------------------------------- 채우기
# request(method, url, payload) -> JSON. 오류는 호출하는 쪽의 예외(일시적 실패)로 올라오고, 그 단계에서 이미 채운 값은 저장한다.

def fill_durations(data_dir, collected: Collected, request, now=None) -> int:
    path = Path(data_dir) / dur.CACHE_NAME
    cache = dur.load_cache(path)
    todo = {}
    for key, votes in collected.recordings.items():
        rec = _winner(votes)
        if rec and not (cache.get(key) or {}).get("sec"):
            todo[key] = rec
    if not todo:
        return 0
    stamp, saved = int(now or time.time()), 0
    try:
        for batch in _chunks(sorted(set(todo.values())), RECORDING_BATCH):
            data = request("POST", API + "metadata/recording/", {"recording_mbids": batch}) or {}
            for key, rec in todo.items():
                length = ((data.get(rec) or {}).get("recording") or {}).get("length")
                if not length:
                    continue
                sec = round(int(length) / 1000)
                if 10 <= sec <= 6 * 3600 and not (cache.get(key) or {}).get("sec"):
                    cache[key] = {"sec": sec, "src": "listenbrainz-mb", "tried": stamp, "mb": True}
                    saved += 1
    finally:
        if saved:
            dur.save_cache(path, cache)
    return saved


def cover_url(release_group: dict) -> str | None:
    caa_id, release = release_group.get("caa_id"), release_group.get("caa_release_mbid")
    return f"{CAA}release/{release}/{caa_id}-{COVER_SIZE}.jpg" if caa_id and release else None


def fill_covers(collected: Collected, request) -> int:
    todo = {key: votes for key, votes in collected.albums.items() if album_art.cached_state(*key) != "hit"}
    if not todo:
        return 0
    groups = {}
    for batch in _chunks(sorted({rg for votes in todo.values() for rg in votes}), RELEASE_GROUP_BATCH):
        data = request("GET", API + "metadata/release_group/", {"release_group_mbids": ",".join(batch)}) or {}
        for rg, info in data.items():
            groups[rg] = (info or {}).get("release_group") or {}
    saved = 0
    for (artist, album), votes in todo.items():
        wanted = {norm(v) for v in album_variants(album)}
        for rg, _ in votes.most_common():
            info = groups.get(rg) or {}
            if not ({norm(v) for v in album_variants(info.get("name") or "")} & wanted - {""}):
                continue
            url = cover_url(info)
            if url:
                album_art._save(album_art._cache_path(artist, album), artist, album, url, "listenbrainz")
                saved += 1
            break                                   # 이름이 맞는 것 중 표가 가장 많은 것만 본다 (커버가 없으면 다른 경로에 맡긴다)
    return saved


def artist_tags(info: dict) -> list[dict]:
    """메타데이터 API 의 아티스트 태그 → [{"name", "count"}] (MusicBrainz 장르로 등록된 것이 있으면 그것만)."""
    tags = [t for t in ((info.get("tag") or {}).get("artist") or []) if t.get("tag")]
    genres = [t for t in tags if t.get("genre_mbid")]
    return scale_tags([{"name": t["tag"], "count": t.get("count", 0)} for t in (genres or tags)])


def fill_tags(collected: Collected, request) -> int:
    todo = {}
    for name, votes in collected.artists.items():
        mbid = _winner(votes)
        if mbid and client.needs_fetch(name):
            todo[name] = mbid
    if not todo:
        return 0
    names_by_mbid = defaultdict(list)
    for name, mbid in todo.items():
        names_by_mbid[mbid].append(name)
    saved = 0
    for batch in _chunks(sorted(names_by_mbid), ARTIST_BATCH):
        data = request("GET", API + "metadata/artist/", {"artist_mbids": ",".join(batch), "inc": "tag"}) or []
        for info in data if isinstance(data, list) else []:
            mbid = info.get("artist_mbid") or info.get("mbid")
            for name in names_by_mbid.get(mbid, []):   # 응답에 없는 아티스트는 저장하지 않는다 (MusicBrainz 검색에 맡긴다)
                client._write_cache(client._cache_path(name), artist_tags(info))
                saved += 1
    return saved


def album_tag_list(info: dict) -> list[dict]:
    """release group 메타데이터 응답의 앨범 태그 → [{"name", "count"}] (MusicBrainz 장르가 있으면 그것만, 0~100 척도). 아티스트 태그(tag.artist)는 쓰지 않는다."""
    tags = [t for t in ((info.get("tag") or {}).get("release_group") or []) if t.get("tag")]
    genres = [t for t in tags if t.get("genre_mbid")]
    return scale_tags([{"name": t["tag"], "count": t.get("count", 0)} for t in (genres or tags)], album_tags.TAG_LIMIT)


def fill_album_tags(collected: Collected, request, path=None, now=None) -> int:
    """
    앨범 장르 태그를 받아 album_tags 캐시에 채운다. 이미 태그를 아는 앨범은 건드리지 않는다.
    앨범 이름은 fill_covers 와 같은 규칙(정규화해서 같을 때만)으로 확인하고, 이름이 맞는 release group 중 표가 가장 많은 것을 쓴다.
    응답에 없거나 이름이 안 맞는 앨범은 저장하지 않는다 (다음에 다시). 받은 앨범은 태그가 없어도 "없음"으로 남긴다.
    """
    path = path or album_tags.CACHE_PATH
    stamp = int(now or time.time())
    cache = album_tags.load_cache(path)
    todo = {key: votes for key, votes in collected.albums.items() if album_tags.needs_fetch(cache.get(album_tags.cache_key(*key)), stamp)}
    if not todo:
        return 0
    groups = {}
    saved = 0

    def store() -> None:
        nonlocal saved
        for (artist, album), votes in todo.items():
            wanted = {norm(v) for v in album_variants(album)}
            for rg, _ in votes.most_common():
                info = groups.get(rg) or {}
                name = (info.get("release_group") or {}).get("name") or ""
                if not ({norm(v) for v in album_variants(name)} & wanted - {""}):
                    continue
                cache[album_tags.cache_key(artist, album)] = {"tags": album_tag_list(info), "src": "listenbrainz", "fetched_at": stamp}
                saved += 1
                break                                   # 이름이 맞는 것 중 표가 가장 많은 것만 본다
        if saved:
            album_tags.save_cache(cache, path)

    try:
        for batch in _chunks(sorted({rg for votes in todo.values() for rg in votes}), RELEASE_GROUP_BATCH):
            data = request("GET", API + "metadata/release_group/", {"release_group_mbids": ",".join(batch), "inc": "tag"}) or {}
            for rg, info in (data.items() if isinstance(data, dict) else []):
                if isinstance(info, dict):
                    groups[rg] = info
    finally:
        store()                                         # 중간에 실패해도 그때까지 받은 것은 남긴다
    return saved

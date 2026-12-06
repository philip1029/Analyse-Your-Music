"""
앨범 MusicBrainz 직접 지정 (data/rules/album_mbid.txt: "아티스트 :: 앨범 -> release-group ID").

MusicBrainz 이름 검색은 제목이 같은 앨범이 여럿이면(예: 제목이 아티스트 이름과 같은 셀프 타이틀) 엉뚱한 앨범을 잡을 수 있다.
그럴 때 사용자가 맞는 앨범의 ID(또는 MusicBrainz 주소)를 직접 적으면, 그 앨범은 이름 검색을 건너뛰고 이 ID 로 정한다:
  - 커버: Cover Art Archive 의 그 release group 앞면 (lastfm/album_art.get_album_art 가 규칙을 먼저 본다)
  - 발매 연도: 그 release group 의 최초 발매일 연도 (data/album_years.json 에 src="musicbrainz:id" 로 적는다. 수동 연도 보정이 있으면 그것이 우선)
규칙 기반이다: 사용자가 고른 ID 만 쓰고, 추측하지 않는다. 읽는 쪽은 네트워크를 쓰지 않는다 (조회는 apply() 한 번, 그것도 사용자가 버튼을 눌렀을 때만).
"""

import os
import re
import tempfile
import threading
import time
from pathlib import Path

from app import rules
from app.lastfm.durations import norm

OVERRIDES_PATH = rules.path("album_mbid.txt")
SRC = "musicbrainz:id"                     # album_years 캐시·커버 캐시에 남기는 출처 표시
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_lock = threading.Lock()


def parse_id(text) -> str:
    """ID 또는 MusicBrainz 주소에서 release-group ID(소문자 36자리)를 꺼낸다. 주소면 release-group 주소여야 한다. 아니면 ValueError."""
    t = str(text or "").strip()
    m = _UUID.search(t)
    if not m:
        raise ValueError("MusicBrainz 앨범(release group) 주소나 36자리 ID를 적어 주세요.")
    if "/" in t:
        before = t[: m.start()].rstrip("/").rsplit("/", 1)[-1].lower()
        if before != "release-group":
            raise ValueError(f"release-group 주소가 아니에요 ('{before}'). 앨범 페이지(…/release-group/…)의 주소를 적어 주세요.")
    return m.group(0).lower()


def _split(line: str):
    s = line.strip()
    if not s or s.startswith("#") or "->" not in s or "::" not in s:
        return None
    left, mbid = s.rsplit("->", 1)
    artist, album = left.split("::", 1)
    try:
        mbid = parse_id(mbid)
    except ValueError:
        return None
    if not album.strip():
        return None
    return ("" if artist.strip() == "*" else norm(artist), norm(album)), mbid


def load(path=OVERRIDES_PATH) -> dict[tuple[str, str], str]:
    """규칙 파일 -> {(아티스트 키 또는 "", 앨범 키): ID}. 형식이 틀린 줄은 건너뛴다."""
    p = Path(path)
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    return dict(r for r in (_split(ln) for ln in lines) if r)


def get(artist, album, path=OVERRIDES_PATH, rules_map=None) -> str | None:
    m = rules_map if rules_map is not None else load(path)
    return m.get((norm(artist), norm(album))) or m.get(("", norm(album)))


def set_mapping(artist: str, album: str, mbid, path=OVERRIDES_PATH) -> str | None:
    """규칙 한 줄을 저장한다 (같은 앨범의 기존 줄은 교체, 설명·다른 줄은 그대로). mbid 가 None 이면 그 앨범의 규칙을 지운다. 잘못되면 ValueError."""
    artist, album = (artist or "").strip(), (album or "").strip()
    if not album:
        raise ValueError("앨범 이름이 비어 있어요.")
    for name in (artist, album):
        if "::" in name or "->" in name or "\n" in name:
            raise ValueError("이름에 '::' 나 '->' 가 들어 있어서 규칙 파일에 적을 수 없어요. 파일을 직접 고쳐 주세요.")
    new_id = parse_id(mbid) if mbid is not None else None
    key = ("" if artist in ("", "*") else norm(artist), norm(album))
    p = Path(path)
    with _lock:
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        out, written = [], False
        for ln in lines:
            parsed = _split(ln)
            if parsed and parsed[0] == key:
                if new_id and not written:
                    out.append(f"{artist or '*'} :: {album} -> {new_id}")
                    written = True
                continue
            out.append(ln)
        if new_id and not written:
            out.append(f"{artist or '*'} :: {album} -> {new_id}")
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + ("\n" if out else ""))
        os.replace(tmp, p)
    return new_id


def apply(artist: str, album: str, mbid, mb, years_path, art_cache_path, rules_path=OVERRIDES_PATH, now=None) -> dict:
    """
    ID 를 확인하고(MusicBrainz 에 있는 release group 인지) 규칙으로 저장한 뒤, 그 앨범의 연도·커버 캐시를 이 ID 기준으로 바로 맞춘다.
    mb: release_group_info(id), cover_url_for_id(id) 를 가진 객체 (테스트에서는 가짜). years_path = album_years 캐시 파일, art_cache_path = 커버 캐시 파일, rules_path = 규칙 파일 경로.
    mbid 가 None 이면 규칙을 지우고, 이 ID 로 맞췄던 연도·커버 캐시도 지운다 (그러면 다음에 자동 조회가 다시 한다).
    반환: {"mbid", "info"(조회한 앨범 정보 또는 None), "year", "cover_url"}. 존재하지 않는 ID·일시적 오류는 ValueError (아무것도 쓰지 않는다).
    """
    from app import album_years
    from app.lastfm import album_art

    now = now or time.time()
    if mbid is None:
        set_mapping(artist, album, None, rules_path)
        _drop_cache(album_years, album_art, artist, album, years_path, art_cache_path)
        return {"mbid": None, "info": None, "year": None, "cover_url": None}

    new_id = parse_id(mbid)
    st, info = mb.release_group_info(new_id)
    if st == "notfound":
        raise ValueError("MusicBrainz 에 없는 ID 예요. 주소를 다시 확인해 주세요.")
    if st != "ok":
        raise ValueError("MusicBrainz 에 지금 닿지 않아요. 잠시 뒤에 다시 해 주세요.")
    cst, cover = mb.cover_url_for_id(new_id)
    if cst == "error":
        raise ValueError("Cover Art Archive 에 지금 닿지 않아요. 잠시 뒤에 다시 해 주세요.")

    set_mapping(artist, album, new_id, rules_path)
    # 커버: 이 ID 에 이미지가 있으면 캐시에 바로 쓴다 (없으면 기존 캐시를 그대로 둔다: 규칙은 저장됐으니 이미지가 올라오면 다음 조회부터 쓴다)
    if cover:
        album_art._save(Path(art_cache_path), artist, album, cover, f"{SRC}:{new_id}")
    # 연도: 이 ID 의 최초 발매 연도. 다른 곳(자동 조회)이 이 줄을 덮어쓰지 않도록 "있는 값"으로 적는다.
    if info.get("year") and years_path is not None:
        cache = album_years.load_cache(years_path)
        cache[album_years.cache_key(artist, album)] = {"year": info["year"], "src": SRC, "mbid": new_id, "tried": int(now), "apple": False}
        album_years.save_cache(years_path, cache)
    return {"mbid": new_id, "info": info, "year": info.get("year"), "cover_url": cover}


def _drop_cache(album_years, album_art, artist, album, years_path, art_cache_path):
    """이 ID 로 맞춰 둔 연도·커버 캐시만 지운다 (다른 출처로 채운 값은 건드리지 않는다)."""
    import json

    if years_path is not None:
        cache = album_years.load_cache(years_path)
        k = album_years.cache_key(artist, album)
        if str((cache.get(k) or {}).get("src", "")).startswith(SRC):
            del cache[k]
            album_years.save_cache(years_path, cache)
    p = Path(art_cache_path)
    try:
        if str(json.loads(p.read_text(encoding="utf-8")).get("src", "")).startswith(SRC):
            p.unlink()
    except (OSError, ValueError):
        pass

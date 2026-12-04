"""
MusicBrainz 에 등록된 이름과 다르게 적힌 앨범을 모아서, 등록된 이름 후보를 보여 주는 곳 (Library 의 "앨범 이름 맞추기").

예) 스크로블한 앨범 이름이 "To Heart" 인데 MusicBrainz 에는 "To Heart Original Sound Track" 으로 등록되어 있다.
이름이 안 맞으면 커버·연도·태그를 자동으로 못 찾으므로, 사용자가 후보 중에서 골라 이름을 바꾼다 (바꾸는 일은 기존 앨범 제목 병합 규칙을 쓴다).

판정은 규칙 기반이다:
  - 등록됨 = 같은 아티스트의 release-group 중 제목이 정규화해서 같은 것이 있다 (musicbrainz.norm 으로 비교). 내 제목 끝의 꼬리표
    (- EP, - Single, (Remastered) 등: album_years.album_variants)를 뗀 제목이 같아도 등록됨으로 본다 (MusicBrainz 제목에는 보통 꼬리표가 없다).
  - 등록 안 됨 = 위가 없다. 후보 = 같은 아티스트의 release-group 중 제목이 내 이름을 포함하거나 내 이름이 그 제목을 포함하는 것.
    그런 게 없으면 아티스트를 빼고 제목만으로 찾아서, 내 이름을 포함하는 제목을 "아티스트가 다른 후보"로 보여 준다.
  - 내 기록의 아티스트 표기가 MusicBrainz 와 다르면(한글 이름 빈지노 / MusicBrainz 의 Beenzino) 그 아티스트의 대표 이름을 찾아
    (data/rules/artist_aliases.txt 의 교체 이름 → 없으면 MusicBrainz 아티스트 검색에서 이름·별칭이 딱 하나로 맞을 때) 그 이름으로 다시 찾는다.
    앨범 제목이 같으면 등록됨이다 (mb_artist 에 그쪽 표기를 남긴다).
  - 후보는 보여 줄 뿐 자동으로 적용하지 않는다 (비슷한 다른 앨범을 추측으로 고르지 않는다).
결과(등록 여부·후보)는 data/album_registry.json 에 캐시한다. 네트워크 오류는 캐시하지 않는다.
"""

import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app.album_years import acquire_lock, album_variants, cache_key, release_lock, touch_lock
from app.lastfm.client import load_artist_aliases
from app.musicbrainz import artist_matches, norm

CACHE_NAME = "album_registry.json"
LOCK_NAME = "album_registry.lock"
LOCK_FRESH_SEC = 120         # 잠금 파일이 이 안에 갱신됐으면 조회가 돌고 있는 것으로 본다 (조회는 앨범마다 잠금을 갱신한다)
VERSION = 8                  # 판정 규칙이 바뀌면 올린다: 낮은 버전의 항목은 '아직 확인 안 함'으로 보고 다시 조회한다
TRUSTED_OLD = {2, 3, 4, 5, 6, 7}      # 이전 판정에서 "등록됨"이던 항목은 새 판정도 같아서 다시 조회하지 않는다. 단 mb_artist 가 있던 항목은 옛 판정이 크레딧 표기를 대표 이름으로 잘못 쓸 수 있어서 다시 조회한다
SAVE_EVERY = 5               # 이만큼 조회할 때마다 캐시를 저장한다 (중간에 멈춰도 남고, 화면의 진행 상황도 갱신된다)
MAX_CANDIDATES = 6
MIN_LEN = 3                  # 정규화한 이름이 이보다 짧으면 포함 관계로 후보를 고르지 않는다 (너무 많이 걸린다)
MAX_TRANSIENT_RUN = 3        # 일시적 오류가 이만큼 연달아 나면 이번 조회를 멈춘다



def _related(want: str, got: str) -> bool:
    """정규화한 두 이름이 서로 다르면서 한쪽이 다른 쪽을 포함하는가."""
    return want != got and min(len(want), len(got)) >= MIN_LEN and (want in got or got in want)


def _spelling(hit: dict, album: str):
    """MusicBrainz 의 앨범 제목이 내 표기와 글자가 다르면(띄어쓰기·기호·대소문자만 다른 경우 등) 그 제목. 같으면 None."""
    return hit["title"] if hit["title"] != album else None


def classify(mb, artist: str, album: str, alias: str | None = None, names: dict | None = None):
    """(상태, 항목). 상태: ok / error(일시적).
    항목: {"registered": bool, "candidates": [{title, artist, year, same_artist}], "mb_artist": MusicBrainz 쪽 아티스트 표기 또는 None}
    mb_artist: 내 기록의 아티스트 표기가 MusicBrainz 와 다를 때(예: 빈지노 / Beenzino) 그쪽 이름. 이때도 앨범 제목이 같으면 등록됨으로 본다.
    alias: data/rules/artist_aliases.txt 에 있는 교체 이름. names: {아티스트: 대표 이름 또는 None} 조회 결과 캐시 (한 번 돌리는 동안만)."""
    variants = album_variants(album)                         # [원래 제목, (있으면) - EP · - Single · (Remastered) 같은 꼬리표를 뗀 제목]
    want = norm(album)
    wants = {norm(v) for v in variants}
    st, hits = _gather(mb, variants, artist)
    if st != "ok":
        return st, None
    same = _same_artist(hits, artist)
    exact = next((h for h in same if norm(h["title"]) in wants), None)
    if exact:
        return "ok", {"registered": True, "candidates": [], "mb_artist": None, "mb_title": _spelling(exact, album)}
    cands = [{**_cand(h), "same_artist": True} for h in same if _related(want, norm(h["title"]))]
    official = None
    if not cands:                                            # 아티스트 표기가 MusicBrainz 와 다른 경우 (한글 이름 등): 그쪽 이름으로 다시 찾는다
        official = alias if alias and norm(alias) != norm(artist) else None
        if official is None:
            if names is not None and artist in names:
                official = names[artist]
            else:
                st, official = mb.artist_official_name(artist)
                if st != "ok":
                    return st, None
                if names is not None:
                    names[artist] = official
        if official:
            st, hits = _gather(mb, variants, official)
            if st != "ok":
                return st, None
            same = _same_artist(hits, official)
            exact = next((h for h in same if norm(h["title"]) in wants), None)
            if exact:
                return "ok", {"registered": True, "candidates": [], "mb_artist": official, "mb_title": _spelling(exact, album)}
            cands = [{**_cand(h), "same_artist": True} for h in same if _related(want, norm(h["title"]))]
    if not cands:                                            # 그래도 없으면 아티스트를 빼고 제목만으로 한 번 더
        st, hits = _gather(mb, variants)
        if st != "ok":
            return st, None
        # 아티스트로 좁힌 검색은 MusicBrainz 의 대표 이름만 보기 때문에, 크레딧에만 내 표기가 있는 앨범(예: Traffic Jammies / トラフィックジャミーズ)을
        # 놓친다. 제목만으로 찾은 결과에서 크레딧에 내 아티스트가 있고 제목이 같으면 등록된 것이다.
        credited = _strict_artist(hits, artist)           # 아티스트를 뺀 검색이라 이름이 정확히 같은 것만 인정한다 (Kill Bill 이 Kill Bill: The Rapper 로 잘못 맞는 것을 막는다)
        exact = next((h for h in credited if norm(h["title"]) in wants), None)
        if exact:
            return "ok", {"registered": True, "candidates": [], "mb_artist": _canonical_for(exact, artist), "mb_title": _spelling(exact, album)}
        cands = [{**_cand(h), "same_artist": True} for h in credited if _related(want, norm(h["title"]))]
        cands += [{**_cand(h), "same_artist": False} for h in hits if h not in credited
                  and norm(h["title"]) != want and want in norm(h["title"]) and len(want) >= MIN_LEN]
    cands.sort(key=lambda c: (not c["same_artist"], abs(len(norm(c["title"])) - len(want)), c["title"]))
    seen, out = set(), []
    for c in cands:                                          # 같은 제목은 하나만 (에디션이 여러 개여도)
        key = (norm(c["title"]), norm(c["artist"]))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return "ok", {"registered": False, "candidates": out[:MAX_CANDIDATES], "mb_artist": official}


def _gather(mb, variants, artist=None):
    """원래 제목으로 찾고, 제목에 꼬리표(- EP 등)가 있으면 뗀 제목으로도 찾는다 (MusicBrainz 의 제목에는 보통 꼬리표가 없다). (상태, 합친 결과)"""
    out = []
    for v in variants:
        st, hits = mb.release_group_hits(v, artist)
        if st != "ok":
            return st, []
        out += hits
        if any(norm(h["title"]) == norm(v) for h in hits):
            break                                            # 이미 같은 제목을 찾았으면 더 부르지 않는다
        for part in _title_parts(v) if artist else []:       # "A/B" 처럼 기호로 이어진 제목은 통째로는 검색에 안 걸리는 일이 있다 (MusicBrainz 의 "A / B"): 아티스트로 좁히고 한 부분만으로 찾는다
            st, more = mb.release_group_hits(part, artist)
            if st != "ok":
                return st, []
            exact = [h for h in more if norm(h["title"]) == norm(v)]
            out += exact                                     # 제목 전체가 같은 결과만 쓴다 (엉뚱한 후보를 늘리지 않는다)
            if exact:
                return "ok", out
    return "ok", out


def _title_parts(title: str) -> list[str]:
    """기호(/ : - 등)로 나뉜 제목의 부분들 (3글자 이상, 긴 것부터, 최대 2개). 기호가 없어 나뉘지 않으면 빈 목록."""
    parts = [p.strip() for p in re.split(r"[^\w\s]+", title) if p.strip()]       # 공백이 아니라 기호만 나눈다
    if len(parts) < 2:
        return []
    return sorted((p for p in parts if len(p) >= MIN_LEN), key=lambda p: (-len(p), p))[:2]


def _strict_artist(hits, artist):
    """크레딧에 표기된 이름 또는 MusicBrainz 대표 이름이 artist 와 정규화해서 정확히 같은 결과."""
    return [h for h in hits if any(norm(n) == norm(artist) for n in h["credits"] + (h.get("canon") or []))]


def _canonical_for(hit: dict, artist: str):
    """MusicBrainz 의 대표 아티스트 이름이 내 표기와 다를 때 그 이름 (대표 이름이 하나로 정해질 때만). 같거나 애매하면 None.
    릴리스에 표기된 이름(credit)은 대표 이름이 아니다: 검정치마 의 앨범에 The Black Skirts 로 표기돼 있어도 대표 이름은 검정치마 다."""
    canon = hit.get("canon") or []
    if not canon or any(norm(n) == norm(artist) for n in canon):
        return None
    return canon[0] if len(canon) == 1 else None


def _same_artist(hits, artist):
    return [h for h in hits if any(artist_matches(artist, n) for n in h["credits"])]


def _cand(hit: dict) -> dict:
    return {"title": hit["title"], "artist": hit["artist"], "year": hit["year"]}


# --------------------------------------------------------------------------- 캐시

def load_cache(path) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("albums", {})
    except (OSError, ValueError):
        return {}


def save_cache(path, albums: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "albums": albums}, f, ensure_ascii=False)
    os.replace(tmp, p)


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _current(entry) -> bool:
    if not entry:
        return False
    if entry.get("v") == VERSION:
        return True
    if entry.get("v") in TRUSTED_OLD and bool(entry.get("registered")) and not entry.get("mb_artist"):
        return True
    # v7 → v8 은 "등록됨" 항목에 MusicBrainz 표기(mb_title)를 더했을 뿐이라, v7 의 "등록 안 됨" 판정은 그대로 유효하다
    return entry.get("v") == 7 and not entry.get("registered")


def state_of(entry, renamed_from: str | None = None) -> str:
    """unchecked / registered / unregistered / ignored / renamed_missing.
    renamed_missing = 이 화면에서 이름을 바꿨는데도(renamed_from = 바꾸기 전 이름) MusicBrainz 에서 아직 못 찾는 앨범."""
    if not _current(entry):
        return "unchecked"
    if entry.get("ignored"):
        return "ignored"
    if entry.get("registered"):
        return "registered"
    return "renamed_missing" if renamed_from else "unregistered"


# --------------------------------------------------------------------------- 잠금 (서버·스크립트·자동 실행이 겹치지 않게)

def lock_path(data_dir) -> Path:
    return Path(data_dir) / LOCK_NAME


def is_running(data_dir) -> bool:
    try:
        return time.time() - lock_path(data_dir).stat().st_mtime <= LOCK_FRESH_SEC
    except OSError:
        return False


def try_lock(data_dir) -> bool:
    return acquire_lock(lock_path(data_dir))


def touch(data_dir) -> None:
    touch_lock(lock_path(data_dir))


def unlock(data_dir) -> None:
    release_lock(lock_path(data_dir))


# --------------------------------------------------------------------------- 조회와 목록

def check_one(cache: dict, mb, artist: str, album: str, names: dict | None = None) -> str:
    """한 앨범을 조회해 캐시에 넣는다 (이미 있으면 다시 조회, 숨김 표시는 유지). 상태 반환: ok / error."""
    st, entry = classify(mb, artist, album, load_artist_aliases().get(artist), names)
    if st != "ok":
        return "error"
    key = cache_key(artist, album)
    ignored = bool((cache.get(key) or {}).get("ignored"))
    cache[key] = {"v": VERSION, "artist": artist, "album": album, "checked": _today(), "ignored": ignored, **entry}
    return "ok"


def scan(pairs, cache: dict, mb, limit: int = 0, progress=None) -> dict:
    """아직 조회하지 않은 앨범을 재생 많은 순으로 조회한다 (pairs 는 재생 많은 순). limit 0 = 전부.
    progress(checked) 는 SAVE_EVERY 개마다 부른다 (캐시 저장·잠금 갱신용)."""
    checked = registered = unregistered = errors = run = 0
    names: dict = {}
    for artist, album, _plays in pairs:
        if (limit and checked >= limit) or run >= MAX_TRANSIENT_RUN:
            break
        if not artist or not album or _current(cache.get(cache_key(artist, album))):
            continue
        if check_one(cache, mb, artist, album, names) == "error":
            errors += 1
            run += 1
            continue
        run = 0
        checked += 1
        if cache[cache_key(artist, album)]["registered"]:
            registered += 1
        else:
            unregistered += 1
        if progress and checked % SAVE_EVERY == 0:
            progress(checked)
    remaining = sum(1 for a, b, _ in pairs if a and b and not _current(cache.get(cache_key(a, b))))
    return {"checked": checked, "registered": registered, "unregistered": unregistered, "errors": errors,
            "remaining": remaining, "stopped_early": run >= MAX_TRANSIENT_RUN}


def renamed_map(rules) -> dict:
    """앨범 제목 병합 규칙 [{kind, artist, variant, canonical}] → {cache_key(아티스트, 바꾼 뒤 이름): 바꾸기 전 이름}"""
    return {cache_key(r["artist"], r["canonical"]): r["variant"] for r in rules if r.get("kind") == "album"}


def list_items(pairs, cache: dict, state: str, q: str, limit: int, offset: int, renamed: dict | None = None) -> dict:
    """state: unregistered / unchecked / ignored / registered / renamed_missing / all. q: 앨범·아티스트 이름 검색.
    renamed: renamed_map() 결과. 반환에 상태별 개수가 항상 들어간다."""
    counts = {"unregistered": 0, "unchecked": 0, "ignored": 0, "registered": 0, "renamed_missing": 0}
    renamed = renamed or {}
    needle = norm(q)
    rows = []
    for artist, album, plays in pairs:
        if not artist or not album:
            continue
        key = cache_key(artist, album)
        entry = cache.get(key)
        s = state_of(entry, renamed.get(key))
        counts[s] += 1
        if state not in ("all", s):
            continue
        if needle and needle not in norm(f"{artist} {album}"):
            continue
        e = entry if _current(entry) else {}
        rows.append({"artist": artist, "album": album, "plays": plays, "state": s, "candidates": e.get("candidates", []),
                     "mb_artist": e.get("mb_artist"), "mb_title": e.get("mb_title"), "checked": e.get("checked"), "renamed_from": renamed.get(key)})
    return {"total": len(rows), "counts": counts, "items": rows[offset:offset + limit]}


def set_ignored(cache: dict, artist: str, album: str, ignored: bool) -> bool:
    """'그대로 두기' 표시. 아직 조회하지 않은 앨범이면 표시할 항목이 없어서 False."""
    entry = cache.get(cache_key(artist, album))
    if not _current(entry):
        return False
    entry["ignored"] = bool(ignored)
    return True


# --------------------------------------------------------------------------- 한꺼번에 바꾸기 (계획 계산)

def _loose(title: str) -> str:
    """앞의 The, 끝의 EP/Single/LP 를 뗀 비교용 이름 (이 정도 차이만 '안전한' 후보로 본다)."""
    t = re.sub(r"^the\s+", "", str(title).strip(), flags=re.IGNORECASE)
    t = re.sub(r"\s+[-–—]?\s*(?:ep|single|lp)\s*$", "", t, flags=re.IGNORECASE)
    return norm(t)


def bulk_plan(cache: dict, artist_rows: dict, locked: set | frozenset = frozenset()) -> dict:
    """MusicBrainz 기준으로 바꿀 것을 미리 계산한다 (바꾸지 않는다).
    artists: 확인된 앨범에서 MusicBrainz 아티스트 표기가 하나로 정해진 아티스트 {artist, to, albums, rows, joins(이미 기록에 있는 이름이라 합쳐짐)}.
             표기가 둘 이상으로 갈리면 ambiguous 로 따로 보여 주고 바꾸지 않는다.
    albums:  같은 아티스트의 후보가 딱 하나인 등록 안 된 앨범 {artist, album, to, year, safe}. safe = The/EP/Single 차이뿐이라 이름이 사실상 같은 경우.
             후보 하나라고 맞는 것은 아니다 (Blackstar → Blackstar Radio Edits 는 다른 앨범) 그래서 safe 가 아니면 기본으로 선택하지 않는다.
    artist_rows: {지금 기록에 있는 아티스트: 행 수}
    locked: 이미 병합 규칙(수동·자동)에 들어 있는 이름들. 사용자가 정해 둔 매핑이라 건드리지 않고 mapped 로만 알려 준다 (기존 매핑과 방향이 엇갈리지 않게).
    linked: 다른 표기와 크레딧 구성 요소를 공유해 앱이 묶어 세는 아티스트라서 기본으로 선택하지 않는다."""
    from app.analysis.keys import _credit_parts
    holders: dict = {}
    for name in artist_rows:
        for part in _credit_parts(name):
            holders.setdefault(part, set()).add(name)
    linked_names = {n for n in artist_rows if any(len(holders[p]) > 1 for p in _credit_parts(n))}
    names: dict = {}
    counts: dict = {}
    albums = []
    for entry in cache.values():
        if not _current(entry) or entry.get("ignored"):
            continue
        a = entry.get("artist")
        if entry.get("mb_artist") and a in artist_rows:
            names.setdefault(a, set()).add(entry["mb_artist"])
            counts[a] = counts.get(a, 0) + 1
        if not entry.get("registered") and a in artist_rows:
            same = [c for c in entry.get("candidates", []) if c.get("same_artist")]
            if len(same) == 1:
                albums.append({"artist": a, "album": entry["album"], "to": same[0]["title"], "year": same[0].get("year"),
                               "safe": _loose(entry["album"]) == _loose(same[0]["title"])})
    artists, ambiguous, mapped = [], [], []
    for a, to in sorted(names.items(), key=lambda kv: -artist_rows[kv[0]]):
        if a in locked or any(t in locked for t in to):
            mapped.append({"artist": a, "to": sorted(to)[0], "rows": artist_rows[a]})
            continue
        back = {t for t in to if a in names.get(t, ())}           # A → B 인데 B → A 도 계획에 있으면 서로 모순이라 둘 다 바꾸지 않는다
        if len(to) == 1 and not back:
            (name,) = to
            artists.append({"artist": a, "to": name, "albums": counts[a], "rows": artist_rows[a], "joins": name in artist_rows,
                            "linked": a in linked_names})
        else:
            ambiguous.append({"artist": a, "options": sorted(to), "rows": artist_rows[a]})
    albums.sort(key=lambda x: (not x["safe"], x["artist"], x["album"]))
    return {"artists": artists, "ambiguous": ambiguous, "mapped": mapped, "albums": albums}

"""
탑스터(앨범 커버 격자)의 후보 앨범을 고르는 계산 (docs/topster-plan.md).

프리셋 = "후보 목록을 돌려주는 함수". 새 프리셋은 함수 하나와 PRESETS 한 줄을 더하면 된다.
규칙 기반(결정적)이고 새 외부 호출이 없다: 내 청취 기록과, 이미 캐시에 있는 값(커버·발매 연도·장르 태그)을 읽기만 한다.

  - 앨범은 앱이 앨범을 세는 방식(keys.resolve_all) 그대로다. 같은 앨범의 크레딧 표기·대소문자 차이는 한 항목이고, 이름은 병합 규칙이 적용된 기록의 표기다.
  - 순서는 항상 같다: 재생 수 많은 순 → 처음 들은 날(설정한 시간대)이 이른 순 → 정규화한 앨범 이름 → 정규화한 아티스트 이름.
    metric="time"(오래 들은 순)이면 첫 기준만 청취 시간(재생마다 곡 길이를 더한 초, 앱의 다른 "시간" 순위와 같은 정의)으로 바뀌고,
    시간이 같으면(길이를 모르는 앨범은 0) 재생 수 → 처음 들은 날 → 이름 순이다.
  - 후보가 모자라면 모자란 채로 돌려준다 (추측으로 채우지 않는다). 내가 안 들은 앨범은 기록에 없으니 후보가 될 수 없다.
  - 연대·장르처럼 아는 비율이 낮을 수 있는 프리셋은 "아는 재생 비율"(coverage)을 같이 돌려줘서 화면이 믿을 만한 정도를 알려 줄 수 있게 한다.
"""

from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

from app import album_tags, album_years, timeutil
from app.analysis import detail_extra
from app.analysis.keys import merged_sources, merged_targets, name_key, resolve_all
from app.analysis.library import select_rows
from app.analysis.listening_time import attach_durations

DEFAULT_COLS = 5
DEFAULT_ROWS = 5
MAX_COLS = 10
MAX_ROWS = 10
MAX_LIMIT = MAX_COLS * MAX_ROWS
METRICS = ("plays", "time")  # 정렬 기준: 재생 수 / 오래 들은(청취 시간) 순
MIN_PLAYS = 1               # 후보가 되려면 기간 안에 이만큼은 들어야 한다 (매개변수 min_plays 로 바꿀 수 있다)
TOP_TAGS = 3                # 앨범(없으면 아티스트)의 상위 몇 개 장르를 그 앨범의 장르로 보나
MIN_TAG_SCORE = 30          # 0~100 척도에서 이 점수 이상인 태그만
GENRE_LIST_MAX = 40         # 장르 선택지 개수
RELIABLE_COVERAGE = 0.7     # decades.RELIABLE_COVERAGE 와 같은 기준 (아는 재생 비율이 이보다 낮으면 reliable=False)

PRESETS_INFO = [
    {"id": "top", "label": "톱 앨범", "params": []},
    {"id": "genre", "label": "장르별", "params": ["genre"]},
    {"id": "decade", "label": "연대별", "params": ["decade"]},
    {"id": "artist", "label": "아티스트별", "params": ["artist"]},
]


# --------------------------------------------------------------------------- 캐시 조회 (읽기 전용)

def cached_cover_url(artist: str, album: str) -> str | None:
    """커버 주소를 캐시에서만 찾는다 (직접 지정한 것 > 조회 캐시). 네트워크를 쓰지 않고, 없으면 None."""
    import json

    from app.lastfm import album_art, cover_overrides

    if not artist or not album:
        return None
    for name in [artist, *merged_sources(artist)]:
        manual = cover_overrides.get_url("album", name, album)
        if manual:
            return manual
        try:
            url = json.loads(album_art._cache_path(name, album).read_text(encoding="utf-8")).get("url")
        except (OSError, ValueError):
            continue
        if url:
            return url
    return None


@dataclass
class Meta:
    """후보 계산이 읽는 캐시 묶음. 테스트에서는 가짜를 넣는다."""
    years: object = field(default_factory=lambda: album_years.AlbumYearLookup(detail_extra.DATA_DIR / album_years.CACHE_NAME))
    album_tags: Callable[[str, str], list | None] = field(default_factory=lambda: album_tags.AlbumTagLookup().get)
    artist_tags: Callable[[str], list] = detail_extra._read_tags
    cover: Callable[[str, str], str | None] = cached_cover_url


_default: Meta | None = None


def default_meta() -> Meta:
    global _default
    if _default is None:
        _default = Meta()
    return _default


# --------------------------------------------------------------------------- 앨범 표

TABLE_COLS = ["key", "artist", "album", "count", "seconds", "first_played", "nk_artist", "nk_album"]


def album_table(df: pd.DataFrame, metric: str = "plays") -> pd.DataFrame:
    """
    앨범별 한 줄 (재생 많은 순 → 처음 들은 날 → 이름; metric="time" 이면 청취 시간 많은 순이 먼저). artist 는 앨범의 대표 아티스트 (비어 있을 수 있다).
    seconds = 그 앨범의 청취 시간(초). 곡 길이를 모르는 재생은 0으로 더한다. metric="plays" 일 때는 계산하지 않아 0이다.
    """
    empty = pd.DataFrame(columns=TABLE_COLS)
    if df is None or len(df) == 0 or "album" not in df:
        return empty
    keys, reps, names = resolve_all(df, "album")
    valid = keys != ""
    if not valid.any():
        return empty
    by_time = metric == "time"
    t = pd.DataFrame({
        "key": keys[valid], "artist": reps[valid], "album": names[valid],
        "utc": pd.to_datetime(df.loc[valid, "utc_time"], utc=True, format="mixed"),
        "sec": attach_durations(df).loc[valid, "dur_sec"].fillna(0) if by_time else 0.0,
    })
    g = t.groupby("key", sort=False).agg(artist=("artist", "first"), album=("album", "first"), count=("key", "size"), first=("utc", "min"), seconds=("sec", "sum")).reset_index(drop=True)
    g["seconds"] = g["seconds"].round().astype(int)
    g["first_played"] = g["first"].dt.tz_convert(timeutil.tz_name()).dt.strftime("%Y-%m-%d")
    g["nk_artist"] = g["artist"].map(name_key)
    g["nk_album"] = g["album"].map(name_key)
    g["key"] = g["nk_artist"] + "\t" + g["nk_album"]
    if by_time:
        g = g.sort_values(["seconds", "count", "first_played", "nk_album", "nk_artist"], ascending=[False, False, True, True, True], kind="stable")
    else:
        g = g.sort_values(["count", "first_played", "nk_album", "nk_artist"], ascending=[False, True, True, True], kind="stable")
    return g[TABLE_COLS].reset_index(drop=True)


def _top_genres(tags) -> list[str]:
    """태그 목록(0~100 점수)에서 점수가 MIN_TAG_SCORE 이상인 상위 TOP_TAGS 개 이름 (소문자, 점수 같으면 이름순)."""
    ok = sorted((t for t in tags or [] if isinstance(t, dict) and t.get("name") and int(t.get("count") or 0) >= MIN_TAG_SCORE),
                key=lambda t: (-int(t.get("count") or 0), str(t["name"]).strip().lower()))
    names: list[str] = []
    for t in ok:
        n = str(t["name"]).strip().lower()
        if n and n not in names:
            names.append(n)
        if len(names) >= TOP_TAGS:
            break
    return names


def _genres(meta: Meta, artist: str, album: str, memo: dict) -> tuple[list[str], str | None]:
    """앨범의 장르 이름들과 출처. 앨범 태그가 있으면 "album", 없으면 아티스트 태그로 대신해서 "artist", 둘 다 없으면 ([], None)."""
    names = _top_genres(meta.album_tags(artist, album)) if artist else []
    if names:
        return names, "album"
    if artist:
        if artist not in memo:
            memo[artist] = _top_genres(meta.artist_tags(artist))
        if memo[artist]:
            return memo[artist], "artist"
    return [], None


def _years(table: pd.DataFrame, meta: Meta) -> list[int | None]:
    out = []
    for a, b in zip(table["artist"], table["album"]):
        entry = meta.years.get(a, b)
        out.append(entry.get("year") if entry else None)
    return out


# --------------------------------------------------------------------------- 프리셋
# 각 프리셋: (앨범 표, 매개변수, Meta) -> (고른 표, 덧붙일 정보 {"coverage": ..., "note": ...})
# 고른 표는 앨범 표의 행 순서를 그대로 유지한다 (정렬은 album_table 한 곳에서만).

def _coverage(known: int, total: int) -> dict:
    pct = known / total if total else 0.0
    return {"known_plays": int(known), "total_plays": int(total), "pct": round(pct, 4), "reliable": pct >= RELIABLE_COVERAGE}


def _preset_top(table, params, meta):
    return table, {}


def _preset_artist(table, params, meta):
    name = (params.get("artist") or "").strip()
    if not name:
        raise ValueError("아티스트를 골라 주세요.")
    want = {name_key(a) for a in [name, *merged_targets(name), *merged_sources(name)] if a}        # 병합 전·후 이름 모두
    return table[table["nk_artist"].isin(want)], {}


def _preset_decade(table, params, meta):
    try:
        decade = int(params.get("decade"))
    except (TypeError, ValueError):
        raise ValueError("연대를 골라 주세요.") from None
    if decade % 10 or not 1900 <= decade <= 2100:
        raise ValueError("연대는 1990 처럼 10년 단위로 적어 주세요.")
    years = pd.Series(_years(table, meta), index=table.index, dtype="object")
    known = years.notna()
    sel = table[known & years.map(lambda y: y is not None and int(y) // 10 * 10 == decade)]
    return sel, {"coverage": _coverage(int(table.loc[known, "count"].sum()), int(table["count"].sum())),
                 "note": "연도는 앨범 발매 연도 기준이고, 연도를 모르는 앨범은 빠져요."}


def _preset_genre(table, params, meta):
    genre = (params.get("genre") or "").strip().lower()
    if not genre:
        raise ValueError("장르를 골라 주세요.")
    memo: dict = {}
    hit, known, from_album = [], 0, 0
    for idx, a, b, c in zip(table.index, table["artist"], table["album"], table["count"]):
        names, src = _genres(meta, a, b, memo)
        if names:
            known += int(c)
            from_album += int(c) if src == "album" else 0
        if genre in names:
            hit.append(idx)
    cov = _coverage(known, int(table["count"].sum()))
    cov["album_plays"] = int(from_album)
    return table.loc[hit], {"coverage": cov, "note": "장르는 앨범 태그를 쓰고, 없는 앨범은 아티스트 태그로 대신해요 (항목에 표시)."}


PRESETS: dict[str, Callable] = {"top": _preset_top, "genre": _preset_genre, "decade": _preset_decade, "artist": _preset_artist}


# --------------------------------------------------------------------------- 후보

def _items(sub: pd.DataFrame, meta: Meta, with_genre_src: bool = False, with_seconds: bool = False) -> list[dict]:
    memo: dict = {}
    out = []
    for r in sub.itertuples():
        entry = meta.years.get(r.artist, r.album)
        item = {
            "key": r.key, "artist": r.artist or None, "album": r.album, "count": int(r.count), "first_played": r.first_played,
            "year": entry.get("year") if entry else None,
            "cover_url": meta.cover(r.artist, r.album),
        }
        if with_seconds:
            item["seconds"] = int(r.seconds)
        if with_genre_src:
            item["genre_src"] = _genres(meta, r.artist, r.album, memo)[1]
        out.append(item)
    return out


def candidates(df: pd.DataFrame, preset: str = "top", params: dict | None = None, limit: int = DEFAULT_COLS * DEFAULT_ROWS,
               min_plays: int = MIN_PLAYS, meta: Meta | None = None, metric: str = "plays") -> dict:
    """
    프리셋이 고른 후보 앨범 (순서대로 limit 개까지). df 는 이미 기간으로 거른 기록.
    metric: "plays"(재생 수 순) 또는 "time"(오래 들은 순 = 청취 시간 순; 항목마다 seconds 가 들어가고 time_coverage 로 길이를 아는 재생 비율을 알려 준다).
    반환: {preset, metric, items, available(후보 총수), total_albums(기록의 앨범 수), coverage, time_coverage, note}. 모르는 프리셋·정렬·빠진 인자는 ValueError.
    """
    if preset not in PRESETS:
        raise ValueError("알 수 없는 프리셋입니다.")
    if metric not in METRICS:
        raise ValueError("정렬은 plays, time 중 하나여야 합니다.")
    meta = meta or default_meta()
    limit = min(max(1, int(limit)), MAX_LIMIT)
    by_time = metric == "time"
    table = album_table(df, metric)
    total_albums = int(len(table))
    sub, info = PRESETS[preset](table, params or {}, meta)
    sub = sub[sub["count"] >= max(1, int(min_plays))]
    note = info.get("note")
    time_cov = None
    if by_time:
        d = attach_durations(df) if df is not None and len(df) else None
        known = int(d["dur_sec"].notna().sum()) if d is not None else 0
        time_cov = _coverage(known, int(len(df)) if d is not None else 0)
        tn = "청취 시간은 재생 횟수 × 곡 길이이고, 길이를 모르는 곡은 0으로 쳐요."
        note = f"{note} {tn}" if note else tn
    return {
        "preset": preset, "metric": metric, "items": _items(sub.head(limit), meta, with_genre_src=preset == "genre", with_seconds=by_time),
        "available": int(len(sub)), "total_albums": total_albums,
        "coverage": info.get("coverage"), "time_coverage": time_cov, "note": note,
    }


def presets_info(df: pd.DataFrame, meta: Meta | None = None) -> dict:
    """프리셋 목록과 연대·장르 선택지 (재생 많은 순)와 각 아는 비율. 기록이 비면 선택지는 빈 목록."""
    meta = meta or default_meta()
    table = album_table(df)
    out = {"presets": PRESETS_INFO, "decades": [], "genres": [], "year_coverage": None, "genre_coverage": None}
    if table.empty:
        return out
    total = int(table["count"].sum())

    years = pd.Series(_years(table, meta), index=table.index, dtype="object")
    known = years.notna()
    decs = (years[known].astype(int) // 10 * 10)
    by_dec = table.loc[known].assign(dec=decs).groupby("dec").agg(albums=("count", "size"), plays=("count", "sum"))
    out["decades"] = [{"decade": int(d), "label": f"{int(d)}s", "albums": int(r.albums), "plays": int(r.plays)} for d, r in by_dec.sort_index().iterrows()]
    out["year_coverage"] = _coverage(int(table.loc[known, "count"].sum()), total)

    memo: dict = {}
    acc: dict[str, list[int]] = {}
    known_plays = from_album = 0
    for a, b, c in zip(table["artist"], table["album"], table["count"]):
        names, src = _genres(meta, a, b, memo)
        if not names:
            continue
        known_plays += int(c)
        from_album += int(c) if src == "album" else 0
        for n in names:
            e = acc.setdefault(n, [0, 0])
            e[0] += 1
            e[1] += int(c)
    top = sorted(acc.items(), key=lambda kv: (-kv[1][1], kv[0]))[:GENRE_LIST_MAX]
    out["genres"] = [{"name": n, "albums": v[0], "plays": v[1]} for n, v in top]
    cov = _coverage(known_plays, total)
    cov["album_plays"] = from_album
    out["genre_coverage"] = cov
    return out


# --------------------------------------------------------------------------- 저장한 칸을 지금 기록에서 다시 찾기

def _album_name_keys(df: pd.DataFrame) -> pd.Series:
    names = df["album"].fillna("").astype(str)
    return names.map({n: name_key(n) for n in pd.unique(names)})


def resolve_slots(df: pd.DataFrame, slots: list, rename_rules: list[dict] | None = None, meta: Meta | None = None) -> list[dict]:
    """
    저장한 칸 → 지금 기록 기준의 앨범. 칸은 (아티스트, 앨범) 이름의 정규화 키로 찾아서, 이름 병합·대소문자 차이가 있어도 이어진다:
      1. 아티스트는 library.select_rows 가 병합 전·후 이름을 모두 본다.
      2. 못 찾으면 앨범 제목 병합 규칙("변형 -> 통일 표기", rename_rules)으로 바뀐 새 제목으로 한 번 더 찾는다.
    그래도 없으면 found=False (저장된 이름은 그대로 돌려줘서 화면이 "찾지 못했어요"로 보여 준다). 재생 수는 전체 기간 기준.
    """
    meta = meta or default_meta()
    nk = _album_name_keys(df) if df is not None and len(df) and "album" in df else None
    out = []
    for slot in slots:
        if not isinstance(slot, dict) or not str(slot.get("album") or "").strip():
            out.append({"empty": True})
            continue
        artist = str(slot.get("artist") or "").strip() or None
        album = str(slot["album"]).strip()
        base = {"empty": False, "found": False, "artist": artist, "album": album, "pinned": bool(slot.get("pinned")),
                "count": 0, "year": None, "cover_url": None}
        rows = None
        if nk is not None:
            names = [album]
            for r in rename_rules or []:
                if r.get("kind") == "album" and name_key(r.get("artist") or "") == name_key(artist or "") and name_key(r.get("variant") or "") == name_key(album):
                    names.append(r.get("canonical") or "")
            for name in [n for n in names if n]:
                cand = df[nk == name_key(name)]
                who = artist
                if who and len(cand) and not (cand["artist"] == who).any():          # 대소문자·띄어쓰기만 다른 아티스트 표기도 같은 아티스트
                    same = sorted(a for a in cand["artist"].fillna("").astype(str).unique() if a and name_key(a) == name_key(who))
                    who = same[0] if same else who
                found = select_rows(cand, "album", who, name) if len(cand) else cand
                if len(found):
                    rows = found
                    break
        if rows is None or rows.empty:
            out.append(base)
            continue
        _, reps, shown = resolve_all(rows, "album")
        rep, title = reps.iloc[0] or None, shown.iloc[0]
        entry = meta.years.get(rep or "", title)
        out.append({**base, "found": True, "artist": rep, "album": title, "count": int(len(rows)),
                    "year": entry.get("year") if entry else None, "cover_url": meta.cover(rep or "", title)})
    return out

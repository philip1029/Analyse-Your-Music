"""
곡·앨범·아티스트 상세(/api/library/*)에 덧붙이는 정보 (docs/layout-restructure-plan.md D6).

규칙 기반(결정적)이고 새 외부 호출이 없다. 내 청취 기록에서 계산하거나, 이미 캐시에 있는 값(발매 연도·장르 태그·곡 길이)을 읽기만 한다.
기존 상세 필드는 건드리지 않고 필드를 **추가만** 한다. 값이 없으면 None / 빈 목록이라서 화면이 그 칸을 숨긴다.
날짜·요일·시간대는 timeutil 의 시간대로 가른다.
"""

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

from app import album_years, timeutil

COMEBACK_GAP_DAYS = 90      # 이만큼(일) 이상 안 듣다가 다시 들은 적이 있으면 "다시 돌아온 시점"으로 보여 준다
TAG_LIMIT = 5               # 장르 태그는 상위 몇 개까지
PEAK_DAY_MIN_PLAYS = 2      # 하루 재생이 이보다 적으면 "가장 많이 들은 날"을 보여 주지 않는다 (매일 1번이면 의미가 없다)

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


# --------------------------------------------------------------------------- 캐시 조회 (읽기 전용)

def _read_tags(artist: str) -> list[dict]:
    """backend/cache/artists 의 장르 태그 캐시를 읽기만 한다. 파일이 없거나 깨졌으면 빈 목록 (여기서는 네트워크를 쓰지 않는다)."""
    from app.lastfm.client import _cache_path      # 태그 캐시 키 규칙은 한 곳(client)만 쓴다

    try:
        data = json.loads(_cache_path(artist).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [t for t in data if isinstance(t, dict) and t.get("name")] if isinstance(data, list) else []


@dataclass
class DetailMeta:
    """상세에 쓰는 캐시 조회 묶음. 테스트에서는 가짜를 넣는다."""
    years: object = field(default_factory=lambda: album_years.AlbumYearLookup(DATA_DIR / album_years.CACHE_NAME))
    tags: Callable[[str], list] = _read_tags
    today: Callable[[], date] = lambda: timeutil.today()      # 호출할 때 읽는다 (테스트가 timeutil 을 바꿔도 따라간다)


_default: DetailMeta | None = None


def default_meta() -> DetailMeta:
    global _default
    if _default is None:
        _default = DetailMeta()
    return _default


# --------------------------------------------------------------------------- 내 기록으로 계산

def local_times(rows: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(rows["utc_time"], utc=True, format="mixed").dt.tz_convert(timeutil.tz_name())


def _year_slice(df: pd.DataFrame, year: int) -> pd.DataFrame:
    """설정한 시간대로 그 해에 들은 행들. 문자열 날짜로 먼저 추려서 시간대 변환은 연말·연초 경계 포함 몇 행만 한다."""
    d = df["utc_time"].astype(str).str[:10]
    coarse = df[(d >= f"{year - 1}-12-30") & (d <= f"{year + 1}-01-02")]
    if coarse.empty:
        return coarse
    return coarse[local_times(coarse).dt.year == year]


def by_year(df: pd.DataFrame, rows: pd.DataFrame, rank_fn: Callable[[pd.DataFrame, pd.DataFrame], dict], today: date) -> list[dict]:
    """
    올해·작년 재생 수와 그 해 안에서의 재생 순위. rows 는 df 에서 고른 이 대상의 행들(df 와 같은 인덱스).
    rank_fn(그해 df, 그해의 이 대상 행들) -> rank_info 결과. 그 해에 들은 적이 없으면 그 해는 빼고, 둘 다 없으면 빈 목록.
    """
    kst = local_times(rows)
    out = []
    for year in (today.year, today.year - 1):
        mine = rows[kst.dt.year == year]
        if mine.empty:
            continue
        rank = rank_fn(_year_slice(df, year), mine)
        out.append({"year": year, "plays": int(len(mine)), "rank": rank.get("plays"), "total": rank.get("total")})
    return out


def peak_day(kst: pd.Series) -> dict | None:
    """가장 많이 들은 날과 그날의 재생 수. 같은 수면 더 이른 날. 하루 최다가 PEAK_DAY_MIN_PLAYS 보다 적으면 None."""
    counts = kst.dt.strftime("%Y-%m-%d").value_counts()
    if counts.empty:
        return None
    top = int(counts.max())
    if top < PEAK_DAY_MIN_PLAYS:
        return None
    return {"date": min(counts[counts == top].index), "plays": top}


def comeback(kst: pd.Series, min_gap: int = COMEBACK_GAP_DAYS) -> dict | None:
    """
    가장 길게 안 듣던 공백과, 그 뒤 다시 들은 날. 날짜 단위(설정한 시간대)로 센다. 공백이 min_gap 일 미만이면 None.
    공백이 같으면 더 최근 것.
    """
    days = pd.to_datetime(sorted(set(kst.dt.strftime("%Y-%m-%d"))))
    if len(days) < 2:
        return None
    gaps = (days[1:] - days[:-1]).days
    best = max(range(len(gaps)), key=lambda i: (gaps[i], i))
    if gaps[best] < min_gap:
        return None
    return {"gap_days": int(gaps[best]), "from": days[best].strftime("%Y-%m-%d"), "returned": days[best + 1].strftime("%Y-%m-%d")}


def distribution(kst: pd.Series) -> dict:
    """요일(월=0 ... 일=6) 7칸, 시(0~23) 24칸 재생 수."""
    wd = kst.dt.day_of_week.value_counts()
    hr = kst.dt.hour.value_counts()
    return {"weekday": [int(wd.get(i, 0)) for i in range(7)], "hours": [int(hr.get(i, 0)) for i in range(24)]}


def sources(rows: pd.DataFrame) -> dict[str, int]:
    """출처(L/B/A/M)별 재생 수, 많은 순. source 열이 없거나 모두 비었으면 빈 사전."""
    if "source" not in rows.columns:
        return {}
    s = rows["source"].dropna().astype(str)
    s = s[s != ""]
    return {k: int(v) for k, v in s.value_counts().items()}


def common(df: pd.DataFrame, rows: pd.DataFrame, kst: pd.Series, rank_fn, meta: DetailMeta, year_rows: pd.DataFrame | None = None) -> dict:
    """세 종류 상세가 함께 받는 필드. kst 는 rows 의 설정 시간대 시각. year_rows 는 올해·작년 재생에 쓸 행들 (없으면 rows)."""
    return {
        "by_year": by_year(df, rows if year_rows is None else year_rows, rank_fn, meta.today()),
        "peak_day": peak_day(kst),
        "comeback": comeback(kst),
        **distribution(kst),
        "sources": sources(rows),
    }


# --------------------------------------------------------------------------- 종류별

def album_share(albums: list[dict], total: int) -> None:
    """아티스트의 앨범 항목마다 share(그 아티스트 전체 재생 중 비중, 0~1)를 더한다. 앨범 이름이 없는 재생은 어느 앨범에도 속하지 않는다."""
    for a in albums:
        a["share"] = round(a["count"] / total, 4) if total else 0.0


def track_shares(tracks: list[dict]) -> int | None:
    """
    앨범 곡 항목마다 share(앨범에서 가장 많이 들은 곡 대비 비율, 0~1)를 더하고, full_listens 를 돌려준다.
    full_listens = 가장 덜 들은 곡의 재생 수 = 전곡을 다 들은 횟수의 하한. 외부 트랙 수는 캐시에 없어서 분모는 "내가 들은 곡"뿐이다. 곡이 2개 미만이면 None.
    """
    if not tracks:
        return None
    top = max(t["count"] for t in tracks)
    for t in tracks:
        t["share"] = round(t["count"] / top, 3) if top else 0.0
    return min(t["count"] for t in tracks) if len(tracks) >= 2 else None


def year_info(meta: DetailMeta, artist: str | None, album: str | None) -> dict:
    """캐시된 앨범 발매 연도 {"year", "year_src"}. 아티스트·앨범을 모르거나 캐시에 연도가 없으면 둘 다 None."""
    entry = meta.years.get(artist, album) if artist and album else None
    year = entry.get("year") if entry else None
    return {"year": year, "year_src": entry.get("src") if year else None}


def album_duration(tracks: list[dict]) -> dict:
    """앨범 길이: 길이를 아는 곡들의 합(초)과 그 곡 수. 하나도 모르면 duration_total 은 None."""
    known = [t["duration"] for t in tracks if t.get("duration")]
    return {"duration_total": int(sum(known)) if known else None, "duration_known": len(known)}


def artist_tags(meta: DetailMeta, artist: str) -> list[dict]:
    """캐시된 장르 태그 상위 TAG_LIMIT 개 (많이 붙은 순, 대소문자만 다른 중복은 앞의 것만)."""
    seen, out = set(), []
    for t in sorted(meta.tags(artist), key=lambda t: -(t.get("count") or 0)):
        key = str(t["name"]).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": str(t["name"]).strip(), "count": int(t.get("count") or 0)})
        if len(out) >= TAG_LIMIT:
            break
    return out

"""청취 스타일 리포트: 위쪽에서 고른 기간(전체·연·월·직접 입력) 한 구간의 취향 라벨 + 새로 만난 음악 + 연속 청취일.

모든 판정은 규칙 기반(결정적)이고 기준값은 아래 상수로 드러낸다. 곡의 템포·에너지 같은 소리 분석은 쓰지 않는다
(스크로블에 없는 정보라서) — 재생 기록에서 셀 수 있는 것만으로 "어떻게 들었는지"를 말한다.
"""

import math

import numpy as np
import pandas as pd

from app import timeutil
from app.analysis.ai_prompt_period import DAYPARTS, _prep, _slice
from app.analysis.keys import key_series

# ── 취향 라벨 기준값 ───────────────────────────────────────────────
MIN_PLAYS = 30                   # 이보다 적게 들은 기간은 라벨을 보류한다 (표본이 너무 작다)
# 기간이 길수록 같은 곡을 다시 들을 기회와 새 아티스트를 만날 기회가 늘어서, 기준값은 기간 종류마다 따로 둔다 (high, low).
#  repeat  = 반복 비율 = 1 - (서로 다른 곡 수 / 재생 수):          high 이상 "반복 감상형" · low 이하 "탐색형" · 사이 "균형형"
#  even    = 하루별 재생량의 고름 (정규화 엔트로피 0~1):            high 이상 "꾸준한" · low 이하 "몰아 듣는" · 사이 "고르게 듣는"
#  novel   = 새 아티스트(이 기간 전에 한 번도 안 들은)의 재생 비율: high 이상 "새 음악 탐험" · low 이하 "익숙한 음악 위주" · 사이 말하지 않음
THRESHOLDS = {
    "week": {"repeat": (0.27, 0.12), "even": (0.93, 0.83), "novel": (0.25, 0.08)},
    "month": {"repeat": (0.38, 0.22), "even": (0.94, 0.85), "novel": (0.25, 0.12)},
    "year": {"repeat": (0.65, 0.50), "even": (0.96, 0.93), "novel": (0.40, 0.20)},
    "all": {"repeat": (0.80, 0.65), "even": (0.96, 0.93), "novel": (0.40, 0.20)},
}
WEEK_MAX_DAYS = 10               # 고른 구간이 이 일수 이하면 주간 기준, MONTH_MAX_DAYS 이하면 월간 기준, 그보다 길면 연간 기준 (기간 선택이 "전체"이면 전체 기준)
MONTH_MAX_DAYS = 62
DAYPART_SHARE = 0.40             # 한 시간대(새벽·오전·오후·저녁밤)가 이 비율 이상이면 그 시간대 리스너
DAYPART_NAMES = {"새벽 (0~6시)": "새벽", "오전 (6~12시)": "오전", "오후 (12~18시)": "오후", "저녁·밤 (18~24시)": "저녁·밤"}


def _evenness(counts: np.ndarray) -> float | None:
    """재생량이 칸(날)마다 얼마나 고른지: 정규화한 엔트로피. 1 = 모든 날 똑같이, 0 = 하루에 전부."""
    n = len(counts)
    total = counts.sum()
    if n < 2 or total <= 0:
        return None
    p = counts[counts > 0] / total
    return float(-(p * np.log2(p)).sum() / math.log2(n))


def _days_in(start: pd.Timestamp, end: pd.Timestamp) -> list[str]:
    return [f"{d:%Y-%m-%d}" for d in pd.date_range(start.normalize(), end.normalize(), freq="D")]


def longest_streak(days_with_plays: set[str], first: pd.Timestamp, last: pd.Timestamp) -> dict:
    """기간 안에서 하루도 빠지지 않고 들은 가장 긴 연속 일수 {"days", "start", "end"}."""
    best = (0, None, None)
    run, run_start = 0, None
    for d in _days_in(first, last):
        if d in days_with_plays:
            run, run_start = (run + 1, run_start) if run else (1, d)
            if run > best[0]:
                best = (run, run_start, d)
        else:
            run = 0
    return {"days": best[0], "start": best[1], "end": best[2]}


def taste_label(cur: pd.DataFrame, before: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp, period: str = "month") -> dict:
    """한 기간의 청취 습관을 규칙으로 요약한다. cur = 그 기간 재생(_prep 된 것), before = 그 이전 전체 기록.
    반환: {"ready", "title", "traits": [...], "persona", "repeat_ratio", "evenness", "novelty", "daypart"}.
    표본이 작거나 비교할 기준이 없으면 그 항목만 비운다 (추측하지 않는다)."""
    plays = len(cur)
    th = THRESHOLDS[period]
    out = {"ready": False, "title": None, "traits": [], "persona": None, "repeat_ratio": None, "evenness": None, "novelty": None, "daypart": None, "daypart_share": None}
    if plays < MIN_PLAYS:
        return out
    out["ready"] = True

    tracks = key_series(cur, "track")
    tracks = tracks[tracks != ""]
    repeat = round(1 - tracks.nunique() / len(tracks), 3) if len(tracks) else None
    out["repeat_ratio"] = repeat
    style = None
    if repeat is not None:
        style = "반복 감상형" if repeat >= th["repeat"][0] else "탐색형" if repeat <= th["repeat"][1] else "균형형"

    day = cur["datetime_kst"].dt.strftime("%Y-%m-%d")
    per_day = day.value_counts()
    days = _days_in(first, last)
    even = _evenness(np.array([per_day.get(d, 0) for d in days], dtype=float))
    out["evenness"] = None if even is None else round(even, 3)
    rhythm = None
    if even is not None:
        rhythm = "꾸준한" if even >= th["even"][0] else "몰아 듣는" if even <= th["even"][1] else "고르게 듣는"

    novelty = None
    if len(before):
        known = set(key_series(before, "artist")) - {""}
        artists = key_series(cur, "artist")
        named = artists[artists != ""]
        if len(named):
            novelty = round(float((~named.isin(known)).mean()), 3)
    out["novelty"] = novelty
    novel_trait = None if novelty is None else "새 음악 탐험" if novelty >= th["novel"][0] else "익숙한 음악 위주" if novelty <= th["novel"][1] else None

    hours = cur["datetime_kst"].dt.hour
    best_part, best_share = None, 0.0
    for name, lo, hi in DAYPARTS:
        share = float(((hours >= lo) & (hours < hi)).mean())
        if share > best_share:
            best_part, best_share = DAYPART_NAMES[name], share
    out["daypart"], out["daypart_share"] = best_part, round(best_share, 3)
    persona = f"{best_part} 리스너" if best_share >= DAYPART_SHARE else "하루 종일 듣는 리스너"
    out["persona"] = persona

    out["title"] = " ".join(x for x in (rhythm, style) if x) or None
    traits = []
    if repeat is not None:
        traits.append({"key": "repeat", "name": "반복 감상", "value": repeat, "verdict": style, "text": f"재생의 {round(repeat * 100)}%가 이미 들은 곡의 반복"})
    if even is not None:
        traits.append({"key": "even", "name": "꾸준함", "value": round(even, 3), "verdict": rhythm, "text": f"하루별 청취량 고름 {round(even * 100)}점"})
    if novelty is not None:
        traits.append({"key": "novel", "name": "새 음악", "value": novelty, "verdict": novel_trait or "보통", "text": f"재생의 {round(novelty * 100)}%가 처음 만난 아티스트"})
    traits.append({"key": "daypart", "name": f"{best_part} 시간대", "value": round(best_share, 3), "verdict": persona, "text": f"{best_part} 시간대에 {round(best_share * 100)}%"})
    out["traits"] = traits
    if novel_trait:
        out["novel_trait"] = novel_trait
    return out


def build_range_report(df_all: pd.DataFrame, start: str | None = None, end: str | None = None) -> dict:
    """고른 기간(start~end, 둘 다 없으면 전체)의 청취 스타일. 날짜는 설정한 시간대 기준 'YYYY-MM-DD' (끝 날짜 포함)."""
    df = _prep(df_all)
    if df.empty:
        raise ValueError("청취 기록이 없습니다.")
    tz = timeutil.tz_name()
    data_first, data_last = df["datetime_kst"].min().normalize(), df["datetime_kst"].max().normalize()
    lo = pd.Timestamp(start, tz=tz) if start else data_first
    hi = pd.Timestamp(end, tz=tz) + pd.Timedelta(days=1) if end else data_last + pd.Timedelta(days=1)
    cur = _slice(df, lo, hi)
    if cur.empty:
        raise ValueError("이 기간에는 청취 기록이 없습니다.")
    before = df[df["datetime_kst"] < lo]
    first, last = max(lo, data_first), min(hi - pd.Timedelta(days=1), data_last)
    days = len(_days_in(first, last))
    kind = "all" if not start and not end else "week" if days <= WEEK_MAX_DAYS else "month" if days <= MONTH_MAX_DAYS else "year"
    day_keys = set(cur["datetime_kst"].dt.strftime("%Y-%m-%d"))

    # 새로 만난 음악: 이 기간 전에는 한 번도 안 들은 아티스트 / 곡 (기록이 이 기간부터 시작이면 모두 "새것"이라 말하지 않는다)
    discoveries = None
    if len(before):
        known_artists = set(key_series(before, "artist")) - {""}
        known_tracks = set(key_series(before, "track")) - {""}
        artists = key_series(cur, "artist")
        tracks = key_series(cur, "track")
        new_rows = cur[(artists != "") & ~artists.isin(known_artists)]
        new_keys = key_series(new_rows, "artist")
        counts = new_keys.value_counts()
        shown = []
        for key, n in counts.head(5).items():            # 보여 줄 이름은 가장 많이 나온 표기
            shown.append({"name": new_rows[new_keys == key]["artist"].mode().iloc[0], "count": int(n)})
        discoveries = {"artists": int(counts.size), "tracks": int(tracks[(tracks != "") & ~tracks.isin(known_tracks)].nunique()), "top": shown}

    return {
        "kind": kind,
        "scrobbles": int(len(cur)),
        "days": days,
        "active_days": len(day_keys),
        "streak": longest_streak(day_keys, first, last),
        "discoveries": discoveries,
        "taste": taste_label(cur, before, first, last, kind),
    }

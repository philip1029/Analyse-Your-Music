"""달마다 가장 많이 들은 아티스트 (리플레이 스토리의 "월별 1위"). 규칙 기반이라 AI 없이 같은 결과가 나온다.

순위 기준: 기본은 재생 횟수, 같으면 들은 시간(곡 길이 x 횟수), 그래도 같으면 이름순. metric="time" 이면 들은 시간이 먼저다
(긴 곡을 듣는 아티스트가 횟수로는 묻히는 경우를 보려고).
"""

import pandas as pd
from app import timeutil

from app.analysis.listening_time import attach_durations


def monthly_leaders(df: pd.DataFrame, metric: str = "plays") -> list[dict]:
    """[{month: "2026-01", name, count(그 달 재생 수), seconds(그 달 들은 시간), month_plays(그 달 전체 재생 수)}] 를 달 순서로."""
    d = df[df["artist"].notna() & (df["artist"] != "")]
    if d.empty:
        return []
    d = attach_durations(d)
    month = pd.to_datetime(d["utc_time"], utc=True, format="mixed").dt.tz_convert(timeutil.tz_name()).dt.strftime("%Y-%m")
    work = pd.DataFrame({"_m": month.values, "artist": d["artist"].astype(str).values, "_s": d["dur_sec"].fillna(0).values})
    g = work.groupby(["_m", "artist"]).agg(count=("artist", "size"), seconds=("_s", "sum")).reset_index()
    first, second = ("seconds", "count") if metric == "time" else ("count", "seconds")
    g = g.sort_values(["_m", first, second, "artist"], ascending=[True, False, False, True], kind="stable")
    totals = work.groupby("_m").size()
    out = []
    for _, r in g.drop_duplicates("_m").iterrows():
        out.append({"month": r["_m"], "name": r["artist"], "count": int(r["count"]), "seconds": int(r["seconds"]), "month_plays": int(totals[r["_m"]])})
    return out

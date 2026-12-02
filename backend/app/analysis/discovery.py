import pandas as pd
from app import timeutil

from app.analysis.keys import key_series


def compute_discovery(df: pd.DataFrame) -> dict:
    """
    트랙/아티스트/앨범 각각의 최초 청취 시점을 찾고,
    월별 신규 발견 개수를 계산한다.
    """
    df = df.copy()
    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["year_month"] = df["datetime_kst"].dt.strftime("%Y-%m")

    df_sorted = df.sort_values("datetime_kst")

    result = {}
    for category, column in [("track", "track"), ("artist", "artist"), ("album", "album")]:
        # 곡명·앨범명만 같은 다른 아티스트의 항목은 별개로 보고 최초 청취를 센다
        keys = key_series(df_sorted, column)
        first_seen = df_sorted[(keys != "") & ~keys.duplicated(keep="first")]

        monthly_new = first_seen.groupby("year_month").size().sort_index()

        result[category] = {
            "total_new": len(first_seen),
            "months": monthly_new.index.tolist(),
            "counts": monthly_new.values.tolist(),
        }

    return result


def get_discovery_timeline(df: pd.DataFrame, category: str = "track", limit: int = 50) -> list[dict]:
    """
    최근에 새로 발견한 순서대로 항목 목록을 반환한다 (타임라인용).
    """
    column_map = {"track": "track", "artist": "artist", "album": "album"}
    column = column_map.get(category, "track")

    df = df.copy()
    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())

    df_sorted = df.sort_values("datetime_kst")
    keys = key_series(df_sorted, column)
    first_seen = df_sorted[(keys != "") & ~keys.duplicated(keep="first")]

    first_seen = first_seen.sort_values("datetime_kst", ascending=False).head(limit)

    results = []
    for _, row in first_seen.iterrows():
        # artist가 NaN(예: 애플 뮤직 유래 기록 중 아티스트를 못 찾은 곡)이면
        # JSON 직렬화 시 "Out of range float values are not JSON compliant: nan"
        # 오류가 나므로 None으로 치환한다.
        artist_value = row["artist"] if column != "artist" else None
        if artist_value is not None and pd.isna(artist_value):
            artist_value = None
        album_value = row["album"] if column == "track" else None
        if album_value is not None and (pd.isna(album_value) or album_value == ""):
            album_value = None
        results.append(
            {
                "name": row[column],
                "artist": artist_value,
                "album": album_value,
                "first_listened": row["datetime_kst"].strftime("%Y-%m-%d %H:%M"),
            }
        )

    return results
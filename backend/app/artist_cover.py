"""사진이 없는 아티스트의 대체 이미지: 그 아티스트의 개인 최고 스크로블 앨범(가장 많이 들은 앨범)의 커버.
앨범 고르기는 규칙 기반이다: 그 아티스트 이름이 정확히 같은 행의 앨범을 재생 수 순(같으면 이름순)으로 센다."""

import pandas as pd

from app.analysis.keys import name_key


def top_albums(df: pd.DataFrame, artist: str, limit: int = 3) -> list[str]:
    """artist 의 앨범을 많이 들은 순으로 최대 limit 개 (이름이 대소문자·띄어쓰기만 다르면 한 앨범으로 세고, 가장 많이 쓰인 표기를 돌려준다)."""
    if df is None or not artist or "album" not in df or "artist" not in df:
        return []
    rows = df.loc[df["artist"] == artist, "album"].fillna("").astype(str)
    rows = rows[rows.str.strip() != ""]
    if rows.empty:
        return []
    keys = rows.map(name_key)
    spelling = rows.groupby(keys).agg(lambda s: s.value_counts().index[0])           # 같은 앨범의 가장 흔한 표기
    counts = keys.value_counts()
    order = sorted(counts.index, key=lambda k: (-int(counts[k]), spelling[k]))
    return [spelling[k] for k in order[:limit]]

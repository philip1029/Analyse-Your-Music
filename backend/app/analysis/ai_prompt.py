"""
AI 분석용 프롬프트 (위쪽에서 고른 기간 전체). 규칙 기반으로 미리 계산한 수치·표만 담고, 해석은 사용자가 붙여 넣는 AI 에게 맡긴다.
월·주·연 단위로 직전 기간과 비교하는 프롬프트는 ai_prompt_period.py, 고른 아티스트·앨범만 담는 프롬프트는 selection.py.
analysis_request(맨 끝 "분석 요청")와 known_artists_block(추천에서 뺄 아티스트 목록)은 두 프롬프트가 같이 쓴다.
"""

import pandas as pd
from app import timeutil
from app.analysis.decades import RELIABLE_COVERAGE, build_decades
from app.analysis.diversity import compute_diversity
from app.analysis.keys import key_series, resolve_all, unique_artists as unique_artists_count, unique_count
from app.analysis.library import ranked_page
from app.analysis.listening_time import fmt_hm, time_summary
from app.analysis.discovery import get_discovery_timeline
from app.analysis.taste import compute_tag_scores, load_artist_tags, resolve_artist_name
from app.analysis.trends import (
    compute_region_trend,
    compute_artist_delta_ranking,
    compute_tag_delta_ranking,
    compute_artist_churn,
    compute_recent_concentration,
)

_BLOCKS = "▁▂▃▄▅▆▇█"

# 프롬프트 첫머리에서 기록을 소개하는 말. 기준 기록은 스크로블(L·B)이고 Apple 재생 로그(A)를 합쳤다 (scripts/sources.py)
DATA_INTRO = "청취 기록(Last.fm·ListenBrainz 스크로블과 Apple Music 재생 로그를 합친 것)"
SOURCE_LABELS = {"A": "Apple 재생 로그", "L": "Last.fm", "B": "ListenBrainz", "M": "로컬 파일 재생 추정"}
# 장르 태그는 ListenBrainz 매핑 → Last.fm → MusicBrainz 순으로 채운다 (CLAUDE.md "외부 서비스")
TAG_BASIS = "아티스트 장르 태그 기준 — MusicBrainz·ListenBrainz·Last.fm 에서 모은 것"
NO_TAGS = "(장르 태그가 아직 없습니다 — 새로고침 뒤 곡 정보 채우기가 끝나면 이 항목이 채워집니다.)"

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
DAYPARTS = [("새벽 (0~6시)", 0, 6), ("오전 (6~12시)", 6, 12), ("오후 (12~18시)", 12, 18), ("저녁·밤 (18~24시)", 18, 24)]

RECENT_WEEKS = 4                # 5·6절: 최근 N주 vs 그 이전 N주. 기간이 2N주보다 짧으면 두 절을 생략한다
TAG_RANK_TOP = 3                # 4절 기간별 장르 순위: 기간마다 상위 몇 개 태그를 보일지
TAG_RANK_MAX_MONTHS = 12        # 기간이 이 달 수보다 길면 월 대신 분기로 묶는다
KNOWN_ARTISTS_MAX = 150         # 추천(D)에서 뺄 "이미 들어 본 아티스트" 목록 길이
KNOWN_ARTISTS_MIN_PLAYS = 3     # 이 횟수 이상 들은 아티스트만 목록 후보 (한두 번 스친 이름은 뺀다)
# 8절 "신곡 vs 구곡": 들은 해 - 앨범 발매연도 구간 (이름, 최소, 최대)
RELEASE_GAPS = [("발매 1년 이내", 0, 1), ("2~5년", 2, 5), ("6~20년", 6, 20), ("20년 초과", 21, None)]


def _sparkline(values: list[float]) -> str:
    max_v = max(values) if values else 0
    if max_v <= 0:
        return _BLOCKS[0] * len(values)
    idx = [min(int((v / max_v) * (len(_BLOCKS) - 1)), len(_BLOCKS) - 1) for v in values]
    return "".join(_BLOCKS[i] for i in idx)


def _table(headers: list[str], rows: list[list]) -> str:
    if not rows:
        return "(데이터 없음)"
    lines = ["| " + " | ".join(headers) + " |"]
    lines.append("|" + "|".join(["---"] * len(headers)) + "|")
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def _pct(part: float, whole: float) -> str:
    if not whole:
        return "-"
    ratio = part / whole * 100
    return "1% 미만" if 0 < ratio < 0.5 else f"{ratio:.0f}%"


def source_note(df: pd.DataFrame) -> str:
    """'Apple 재생 로그(A) 31,244행(71%) / Last.fm(L) ...' — 출처 열이 없으면 그렇다고 적는다."""
    if "source" not in df or not len(df):
        return "기록 출처: 정보 없음"
    counts = df["source"].fillna("").astype(str).value_counts()
    order = [k for k in SOURCE_LABELS if counts.get(k, 0)] + sorted(k for k in counts.index if k not in SOURCE_LABELS)
    parts = []
    for k in order:
        name = SOURCE_LABELS.get(k, f"기타({k or '빈 값'})")
        code = f"({k})" if k in SOURCE_LABELS else ""
        parts.append(f"{name}{code} {int(counts[k]):,}행({_pct(counts[k], len(df))})")
    return "기록 출처: " + " / ".join(parts)


def _partial_months(dt: pd.Series) -> dict[str, int]:
    """기록이 한 달을 다 덮지 못하는 첫 달·마지막 달: {'YYYY-MM': 기록이 있는 날 수(달력 기준)}."""
    if not len(dt):
        return {}
    first, last = dt.min(), dt.max()
    first_m, last_m = f"{first:%Y-%m}", f"{last:%Y-%m}"
    out = {}
    if first_m == last_m:
        if first.day > 1 or last.day < last.days_in_month:
            out[first_m] = last.day - first.day + 1
        return out
    if first.day > 1:
        out[first_m] = first.days_in_month - first.day + 1
    if last.day < last.days_in_month:
        out[last_m] = last.day
    return out


def _month_label(month: str, partial: dict[str, int]) -> str:
    return f"{month} ({partial[month]}일치)" if month in partial else month


def _item_name(item: dict, category: str) -> str:
    return f"{item['artist']} - {item['name']}" if item.get("artist") and category != "artist" else item["name"]


def _ranking_lines(df: pd.DataFrame) -> list[str]:
    """2절: 재생 횟수 Top 10 에 청취 시간을 같이 싣고, 청취 시간으로만 Top 10 에 드는 항목은 한 줄로 덧붙인다."""
    lines = ["## 2. 순위 (재생 횟수 기준, 청취 시간 함께)"]
    for cat, name in [("artist", "아티스트"), ("track", "트랙"), ("album", "앨범")]:
        by_plays = ranked_page(df, cat, 0, 10, "plays", with_seconds=True)["items"]
        by_time = ranked_page(df, cat, 0, 10, "time")["items"]
        lines.append(f"### Top 10 {name}")
        lines.append(_table(["순위", name, "재생 횟수", "청취 시간"],
                            [[i, _item_name(it, cat), it["count"], fmt_hm(it["seconds"])] for i, it in enumerate(by_plays, 1)]))
        shown = {(it.get("artist"), it["name"]) for it in by_plays}
        extra = [(i, it) for i, it in enumerate(by_time, 1) if (it.get("artist"), it["name"]) not in shown]
        if extra:
            lines.append("- 청취 시간 기준 순위로는 Top 10 이지만 재생 횟수로는 밖인 항목: "
                         + ", ".join(f"{_item_name(it, cat)} (시간순 {i}위, {fmt_hm(it['seconds'])}, {it['count']}회)" for i, it in extra))
        elif by_plays:
            lines.append("- 청취 시간 기준 순위 Top 10 도 같은 항목들입니다 (순서만 다를 수 있음).")
        lines.append("")
    return lines


def _period_keys(dt: pd.Series) -> tuple[pd.Series, str]:
    """4절 장르 순위의 기간 단위: 기간이 걸친 달 수(기록이 빈 달 포함)가 TAG_RANK_MAX_MONTHS 이하면 월, 넘으면 분기."""
    months = dt.dt.strftime("%Y-%m")
    first, last = dt.min(), dt.max()
    if (last.year - first.year) * 12 + last.month - first.month + 1 <= TAG_RANK_MAX_MONTHS:
        return months, "월"
    return dt.dt.year.astype(str) + "-Q" + dt.dt.quarter.astype(str), "분기"


def _tag_rank_rows(df: pd.DataFrame, dt: pd.Series) -> tuple[list[list], str]:
    """기간마다 그 기간 안의 상위 태그와 비중(그 기간 태그 점수 합 대비 %)."""
    keys, unit = _period_keys(dt)
    cache: dict[str, list] = {}
    rows = []
    for period in sorted(keys.unique()):
        part = df[keys == period]
        artists = part["artist"].fillna("")
        scores: dict[str, float] = {}
        for artist, plays in artists[artists != ""].value_counts().items():
            for tag in load_artist_tags(resolve_artist_name(artist), cache)[:5]:
                name = tag["name"].lower()
                scores[name] = scores.get(name, 0.0) + tag["count"] / 100 * plays
        total = sum(scores.values())
        top = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:TAG_RANK_TOP]
        cells = [f"{t} ({s / total * 100:.0f}%)" for t, s in top] if total else []
        rows.append([period] + cells + ["-"] * (TAG_RANK_TOP - len(cells)))
    return rows, unit


def _discovery_lines(df: pd.DataFrame, dt: pd.Series, history: pd.DataFrame | None) -> list[str]:
    """
    이 기간에 '처음' 들은 아티스트·앨범·곡과, 달마다 재생 중 '그달 처음 들은 곡'이 차지한 비중(새 음악 탐색 대 다시 듣기).
    처음 여부는 전체 기록(history)으로 판단한다 (기간 안에서만 보면 기간 첫 주는 전부 새것이 된다).
    history 는 df 와 같은 기록을 날짜로만 거르기 전 원본이어야 한다 (main 의 get_filtered_df(None, None)).
    """
    hist = history if history is not None and len(history) else df
    hdt = pd.to_datetime(hist["utc_time"], utc=True, format="mixed").dt.tz_convert(timeutil.tz_name())
    start, end = dt.min(), dt.max()
    in_range = (hdt >= start) & (hdt <= end)
    from_start = start <= hdt.min() + pd.Timedelta(days=1)      # 기간이 기록의 시작부터면 기간 안의 모든 것이 '처음'이다
    months = [str(p) for p in pd.period_range(f"{start:%Y-%m}", f"{end:%Y-%m}", freq="M")]
    hmonth = hdt.dt.strftime("%Y-%m")

    found = {}
    for column in ("artist", "album", "track"):
        keys = key_series(hist, column)
        valid = keys != ""
        first = hdt[valid].groupby(keys[valid]).min()
        found[column] = (keys, valid, first[(first >= start) & (first <= end)])

    lines = ["### 새로 만난 음악 (전체 기록에서 처음 들은 것)"]
    if from_start:
        lines.append("- 기간이 기록의 시작부터라 기간 안의 모든 항목이 '처음'입니다. 총량 대신 아래 월별 흐름을 봐 주세요. "
                     "기록 첫 몇 달은 그전부터 듣던 음악도 '처음'으로 잡혀 부풀려져 있습니다.")
    else:
        art, alb, trk = (len(found[c][2]) for c in ("artist", "album", "track"))
        lines.append(f"- 이 기간에 처음 들은 것: 아티스트 {art:,}명, 앨범 {alb:,}개, 곡 {trk:,}개")
        keys = found["track"][0]
        new_plays = int((in_range & keys.isin(set(found["track"][2].index))).sum())
        lines.append(f"- 처음 들은 곡의 재생이 이 기간 재생에서 차지하는 비중: {_pct(new_plays, int(in_range.sum()))} (나머지는 이미 알던 곡을 다시 들은 것)")

    new_artists = found["artist"][2]
    per_month = new_artists.dt.strftime("%Y-%m").value_counts()
    vals = [int(per_month.get(m, 0)) for m in months]
    if len(months) > 1 and max(vals):
        lines.append(f"- 월별 처음 들은 아티스트 수: {_sparkline(vals)}  (왼쪽={months[0]} → 오른쪽={months[-1]}, "
                     f"최대 {max(vals)}명: {months[vals.index(max(vals))]})")

    # 달마다 '그달 처음 들은 곡'의 재생 비중: 높으면 새 곡을 찾아 듣고, 낮으면 아는 곡을 다시 듣는 달
    keys, valid, _ = found["track"]
    first_month = hmonth[valid].groupby(keys[valid]).min()
    rows = in_range & valid
    is_new = hmonth[rows] == keys[rows].map(first_month)
    share = is_new.groupby(hmonth[rows]).mean()
    svals = [round(float(share.get(m, 0)) * 100) for m in months]
    if len(months) > 1:
        lines.append(f"- 월별 '그달 처음 들은 곡'의 재생 비중(%): {_sparkline(svals)}  값: {svals}  "
                     "(높을수록 새 곡 탐색, 낮을수록 아는 곡 반복)")
    lines.append("")
    return lines


def _release_lines(df: pd.DataFrame, dt: pd.Series, year_lookup) -> tuple[list[str], float | None]:
    """8절: 앨범 발매 연대 분포와, 들은 해 기준 '발매 후 몇 년 된 앨범'을 들었는지. 반환: (줄, 발매연도를 아는 재생 비율)."""
    lines = ["## 8. 발매 연대 · 신곡 vs 구곡 (앨범 발매연도 기준)"]
    if year_lookup is None:
        lines += ["※ 앨범 발매연도 정보를 쓰지 않아 이 항목은 계산에서 제외했습니다.", ""]
        return lines, None
    dec = build_decades(df, year_lookup)
    cov = dec["coverage"]
    if not cov["known_plays"]:
        lines += ["※ 발매연도를 아는 앨범의 재생이 없어 이 항목은 계산에서 제외했습니다 (새로고침 뒤 곡 정보 채우기가 끝나면 채워집니다).", ""]
        return lines, cov["pct"]
    lines.append(f"- 발매연도를 아는 재생: {cov['pct'] * 100:.0f}% ({cov['known_plays']:,}/{cov['total_plays']:,}회, "
                 f"앨범 {cov['known_albums']:,}/{cov['total_albums']:,}개). 연도는 MusicBrainz 우선 · Apple 보조 · 수동 보정이며, "
                 f"앨범(첫 발매) 기준이라 컴필레이션·재발매는 곡의 실제 발매보다 늦게 잡힐 수 있습니다.")
    if not dec["reliable"]:
        lines.append(f"- 발매연도를 아는 재생이 {RELIABLE_COVERAGE * 100:.0f}% 미만이라 이 절의 비중은 '불확실'로 다뤄 주세요.")
    lines.append("")
    known = cov["known_plays"]
    lines.append("### 발매 연대별 재생")
    lines.append(_table(
        ["연대", "재생 횟수", "비중(연도 아는 재생 대비)", "많이 들은 앨범"],
        [[d["label"], d["plays"], _pct(d["plays"], known),
          ", ".join(f"{t['artist']} - {t['album']} ({t['year']})" for t in d["top"][:2]) or "-"]
         for d in dec["decades"] if d["plays"]],
    ))
    lines.append("")

    keys, reps, names = resolve_all(df, "album")
    valid = keys != ""
    albums = pd.DataFrame({"k": keys[valid], "a": reps[valid], "n": names[valid]}).drop_duplicates("k")
    year_of = {}
    for r in albums.itertuples():
        entry = year_lookup.get(r.a, r.n)
        if entry and entry.get("year"):
            year_of[r.k] = int(entry["year"])
    release = keys.map(year_of)
    gap = dt.dt.year - release
    later = int((gap < 0).sum())
    rows = []
    for year in sorted(dt.dt.year.unique()) + ["전체"]:
        g = gap[(gap >= 0) & ((dt.dt.year == year) if year != "전체" else True)].dropna()
        if not len(g):
            continue
        cells = [_pct(int(((g >= lo) & (g <= hi if hi is not None else True)).sum()), len(g)) for _, lo, hi in RELEASE_GAPS]
        rows.append([f"{year}년" if year != "전체" else year, f"{len(g):,}"] + cells)
    lines.append("### 들은 해 기준, 발매된 지 얼마나 된 앨범을 들었나 (재생 비중)")
    lines.append(_table(["들은 해", "연도 아는 재생"] + [name for name, _, _ in RELEASE_GAPS], rows))
    if later:
        lines.append(f"- 발매연도가 들은 날보다 늦은 재생 {later:,}회는 뺐습니다 (재발매·리마스터 연도로 잡혔을 수 있음).")
    lines.append("")
    return lines, cov["pct"]


def known_artists_block(df_all: pd.DataFrame) -> list[str]:
    """추천(D)에서 뺄 '이미 들어 본 아티스트'. 프롬프트 표에 나온 아티스트만 빼면 이미 아는 아티스트를 추천받기 쉬워서 따로 붙인다."""
    artists = df_all["artist"].fillna("").astype(str)
    counts = artists[artists != ""].value_counts()
    counts = counts[counts >= KNOWN_ARTISTS_MIN_PLAYS]
    if counts.empty:
        return []
    ordered = sorted(counts.items(), key=lambda kv: (-int(kv[1]), kv[0]))       # 동률은 이름순 (실행마다 같은 순서)
    names = [name for name, _ in ordered[:KNOWN_ARTISTS_MAX]]
    return [
        f"## 참고: 이미 들어 본 아티스트 (전체 기록에서 {KNOWN_ARTISTS_MIN_PLAYS}회 이상 들은 {len(counts):,}명 중 재생 많은 순 {len(names)}명)",
        "추천(D)에서 제외할 목록입니다. 이 목록에 없어도 제가 이미 들어 본 아티스트일 수 있습니다.",
        "; ".join(names),       # 이름에 쉼표가 든 아티스트(Tyler, The Creator)가 있어 세미콜론으로 나눈다
        "",
    ]


def build_ai_prompt(df: pd.DataFrame, history: pd.DataFrame | None = None, year_lookup=None) -> str:
    """
    df: 위쪽에서 고른 기간의 기록. history: 날짜로 거르기 전 전체 기록 (처음 들은 것·이미 아는 아티스트 판단용, 없으면 df).
    year_lookup: 앨범 발매연도 조회 (album_years.AlbumYearLookup, 없으면 8절을 뺀다).
    """
    df = df.copy()
    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    dt = df["datetime_kst"]
    history = history if history is not None and len(history) else df

    total_scrobbles = len(df)
    unique_artists = unique_artists_count(df)
    unique_tracks = unique_count(df, "track")
    unique_albums = unique_count(df, "album")
    first_date = dt.min().strftime("%Y-%m-%d")
    last_date = dt.max().strftime("%Y-%m-%d")
    span_days = (dt.max() - dt.min()).days
    partial = _partial_months(dt)
    tag_scores = compute_tag_scores(df[df["artist"].fillna("") != ""])     # 빈 아티스트는 한 명으로 세지 않는다 (고유 아티스트 수와 같은 기준)

    lines = []
    lines.append(
        f"당신은 음악 청취 데이터를 분석하는 전문가입니다. 아래는 제 {DATA_INTRO}을 정리한 "
        "수치 데이터입니다 (해석은 최소화하고 계산된 수치/표 위주로 정리했습니다). "
        f"모든 시각은 {timeutil.describe()} 기준입니다. 이 데이터를 바탕으로 분석해 주세요.\n"
    )

    # 1. 기본 통계
    lines.append("## 1. 기본 통계")
    lines.append(f"- 데이터 기간: {first_date} ~ {last_date}")
    lines.append(f"- 총 스크로블 수: {total_scrobbles:,}회")
    lines.append(f"- 고유 아티스트 수: {unique_artists}명")
    lines.append(f"- 고유 트랙 수: {unique_tracks}개")
    lines.append(f"- 고유 앨범 수: {unique_albums}개")
    ts = time_summary(df)
    busiest = ts["busiest_day"]
    lines.append(f"- 총 청취 시간(추정): {fmt_hm(ts['total_seconds'])} (곡 길이를 아는 재생 {ts['coverage'] * 100:.0f}% 기준, "
                 f"스크로블 횟수 x 곡 길이라 끝까지 들었다고 가정한 상한)")
    lines.append(f"- 하루 평균 청취 시간: {fmt_hm(ts['avg_seconds_per_day'])} (기간 {ts['days']}일 기준) · "
                 f"청취한 날 평균 {fmt_hm(ts['avg_seconds_per_active_day'])}")
    if busiest:
        lines.append(f"- 가장 많이 들은 날: {busiest['date']} ({fmt_hm(busiest['seconds'])}, {busiest['plays']}회)")
    lines.append("")

    release_lines, year_coverage = _release_lines(df, dt, year_lookup)

    # 1-2. 데이터 신뢰도: 분석 요청의 원칙 2("불확실" 분류)가 근거로 삼을 값을 한곳에 모은다
    lines.append("### 데이터 신뢰도 (분석할 때 감안할 점)")
    lines.append(f"- {source_note(df)}")
    lines.append(f"- 곡 길이를 아는 재생: {ts['coverage'] * 100:.0f}% (청취 시간 수치는 이 재생만 반영)")
    lines.append(f"- 장르 태그가 있는 아티스트: {tag_scores['covered_artists']:,}/{tag_scores['total_artists']:,}명 "
                 f"(재생 기준 {_pct(tag_scores['covered_plays'], tag_scores['total_plays'])})")
    if year_coverage is not None:
        lines.append(f"- 앨범 발매연도를 아는 재생: {year_coverage * 100:.0f}%")
    if partial:
        lines.append("- 기록이 한 달을 다 덮지 못하는 달: " + ", ".join(f"{m} ({n}일치)" for m, n in partial.items())
                     + " → 월별 비교에서 이 달의 총량은 작게 보입니다.")
    empty_artist = int((df["artist"].fillna("") == "").sum())
    if empty_artist:
        lines.append(f"- 아티스트가 비어 있는 {empty_artist:,}행은 아티스트 통계에서 제외됨")
    lines.append("")

    # 2. 순위 (재생 횟수 + 청취 시간)
    lines.extend(_ranking_lines(df))

    # 3. 언어/지역권 트렌드
    region_trend = compute_region_trend(df, recent_months=3)
    lines.append("## 3. 언어/지역권 트렌드")
    lines.append(
        "(아티스트 장르 태그(japanese/korean 등)를 우선 사용하고, 태그가 없는 경우 "
        "문자 체계(한글/가나/한자/라틴)로 보완 분류. 로마자 표기 아티스트는 태그가 없으면 "
        "'영어권'으로 잡힐 수 있어 실제보다 과소 추정될 수 있음)"
    )
    lines.append("")
    periods = region_trend["periods"]
    last_month = periods[-1]
    last_partial = last_month in partial and len(periods) >= 2
    lines.append("### 월별 권역 재생 비중(%) 추이")
    region_rows = []
    for region in region_trend["regions"]:
        pct_values = region_trend["monthly_pct"][region]
        row = [region, _sparkline(pct_values)]
        if last_partial:
            row += [f"{pct_values[-2]}%", f"{pct_values[-1]}%"]
        else:
            row.append(f"{pct_values[-1]}%" if pct_values else "-")
        region_rows.append(row)
    heads = ["권역", "추이(왼쪽=과거 → 오른쪽=최근)"]
    heads += ([f"마지막으로 다 찬 달({periods[-2]})", f"{_month_label(last_month, partial)} 비중"] if last_partial
              else [f"최신월({last_month}) 비중"])
    lines.append(_table(heads, region_rows))
    lines.append(f"기간: {periods[0]} ~ {last_month}")
    lines.append("")
    lines.append(f"### 최근 {len(region_trend['recent_months'])}개월 평균 vs 그 이전 평균 비교"
                 + (f" (최근 구간의 마지막 달 {last_month}은 {partial[last_month]}일치만 있음)" if last_month in partial else ""))
    delta_rows = [
        [
            region,
            f"{region_trend['prior_avg_pct'].get(region, 0)}%",
            f"{region_trend['recent_avg_pct'].get(region, 0)}%",
            f"{region_trend['delta_pp'].get(region, 0):+.1f}%p",
        ]
        for region in region_trend["regions"]
    ]
    lines.append(_table(["권역", "이전 평균", "최근 평균", "증감"], delta_rows))
    lines.append("")

    # 4. 장르/태그
    lines.append(f"## 4. 장르/태그 ({TAG_BASIS}, {tag_scores['covered_artists']}/{tag_scores['total_artists']} 아티스트 반영)")
    if tag_scores["scores"]:
        total_score = tag_scores["total_score"] or 1
        top_tags = sorted(tag_scores["scores"].items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        lines.append("### 선호 장르 Top 10 (비중 = 재생 횟수 x 태그 강도로 매긴 점수의 합 대비)")
        lines.append(_table(["순위", "태그", "비중"], [[i, t, f"{s / total_score * 100:.1f}%"] for i, (t, s) in enumerate(top_tags, 1)]))
        lines.append("")
        rank_rows, unit = _tag_rank_rows(df, dt)
        if rank_rows:
            lines.append(f"### {unit}별 장르 순위 (그 {unit} 안의 상위 {TAG_RANK_TOP}개 태그와 비중, 표의 첫 줄·마지막 줄은 일부 기간일 수 있음)")
            lines.append(_table([unit] + [f"{i}위" for i in range(1, TAG_RANK_TOP + 1)], rank_rows))
            lines.append("")
    else:
        lines.append(NO_TAGS)
        lines.append("")

    # 5·6. 최근 N주 vs 그 이전 N주: 기간이 짧으면 '이전' 구간이 기록 밖이라 모든 아티스트가 급상승으로 보이므로 생략한다
    can_compare = span_days >= RECENT_WEEKS * 7 * 2
    skip_note = (f"(생략: 기간이 {span_days + 1}일이라 최근 {RECENT_WEEKS}주와 그 이전 {RECENT_WEEKS}주를 비교할 수 없습니다. "
                 f"{RECENT_WEEKS * 2}주 이상을 고르면 채워집니다.)")
    if can_compare:
        artist_delta = compute_artist_delta_ranking(df, recent_weeks=RECENT_WEEKS, top_n=10)
        tag_delta = compute_tag_delta_ranking(df, recent_weeks=RECENT_WEEKS, top_n=10)
        churn = compute_artist_churn(df, recent_weeks=RECENT_WEEKS, top_n=10)
        lines.append(
            f"## 5. 급상승/급하락 (최근 {artist_delta['recent_weeks']}주: "
            f"{artist_delta['recent_range'][0]} ~ {artist_delta['recent_range'][1]} "
            f"vs 그 이전 {artist_delta['recent_weeks']}주: "
            f"{artist_delta['prior_range'][0]} ~ {artist_delta['prior_range'][1]})"
        )
        lines.append("### 아티스트 급상승 Top 10")
        lines.append(_table(["아티스트", "이전 재생", "최근 재생", "증감"],
                            [[d["name"], d["prior"], d["recent"], f"{d['delta']:+d}"] for d in artist_delta["top_gainers"]]))
        lines.append("")
        lines.append("### 아티스트 급하락 Top 10")
        lines.append(_table(["아티스트", "이전 재생", "최근 재생", "증감"],
                            [[d["name"], d["prior"], d["recent"], f"{d['delta']:+d}"] for d in artist_delta["top_decliners"]]))
        lines.append("")
        lines.append("### 장르 급상승 Top 10 (가중치 = 재생 횟수 x 태그 강도)")
        lines.append(_table(["태그", "이전 가중치", "최근 가중치", "증감"],
                            [[d["name"], d["prior"], d["recent"], f"{d['delta']:+.1f}"] for d in tag_delta["top_gainers"]]))
        lines.append("")
        lines.append("### 장르 급하락 Top 10 (가중치 = 재생 횟수 x 태그 강도)")
        lines.append(_table(["태그", "이전 가중치", "최근 가중치", "증감"],
                            [[d["name"], d["prior"], d["recent"], f"{d['delta']:+.1f}"] for d in tag_delta["top_decliners"]]))
        lines.append("")

        lines.append(f"## 6. 이탈/재발견 아티스트 (기준: 최근 {churn['recent_weeks']}주)")
        lines.append(f"### 이탈 (그 이전엔 꾸준히 들었으나 최근 {churn['recent_weeks']}주간 재생 0회)")
        lines.append(_table(["아티스트", "과거 누적 재생", "과거 주당 평균"],
                            [[c["name"], c["history_plays"], c["history_weekly_avg"]] for c in churn["churned"]]))
        lines.append("")
        lines.append("### 재발견 (과거 대비 최근 재생 빈도 급증, 배수 기준)")
        lines.append(_table(
            ["아티스트", "과거 누적 재생", "과거 주당 평균", "최근 재생", "배수"],
            [[c["name"], c["history_plays"], c["history_weekly_avg"], c["recent_plays"], f"x{c['surge_multiple']}"] for c in churn["rediscovered"]],
        ))
        lines.append("")
    else:
        lines += [f"## 5. 급상승/급하락 (최근 {RECENT_WEEKS}주 vs 그 이전 {RECENT_WEEKS}주)", skip_note, ""]
        lines += [f"## 6. 이탈/재발견 아티스트 (기준: 최근 {RECENT_WEEKS}주)", skip_note, ""]

    # 7. 소비 패턴
    diversity = compute_diversity(df)
    lines.append("## 7. 소비 패턴")
    lines.append("### 다양성 지표")
    diversity_rows = []
    for key, label in [("artist", "아티스트"), ("track", "트랙"), ("album", "앨범")]:
        m = diversity[key]
        diversity_rows.append([label, f"{round(m['normalized_entropy'] * 100)}/100", f"{m['top10pct_concentration']}%",
                               f"{m['most_played']['name']} ({m['most_played']['count']}회)"])
    lines.append(_table(["구분", "다양성 점수", "상위 10% 집중도", "최다 재생"], diversity_rows))
    lines.append("")

    lines.extend(_discovery_lines(df, dt, history))

    monthly_counts = df.groupby(dt.dt.strftime("%Y-%m")).size().sort_index()
    lines.append("### 월별 청취량 추이")
    lines.append(f"추이: {_sparkline(list(monthly_counts.values))}  (왼쪽={monthly_counts.index[0]} → 오른쪽={monthly_counts.index[-1]})")
    lines.append(_table(["월", "재생 횟수"], [[_month_label(p, partial), int(c)] for p, c in monthly_counts.items()]))
    lines.append("")

    weekday_counts = dt.dt.day_of_week.value_counts().reindex(range(7), fill_value=0)
    lines.append("### 요일별 청취 분포")
    lines.append(_table(["요일", *WEEKDAYS], [["재생 횟수", *[int(v) for v in weekday_counts.values]]]))
    lines.append("")

    hourly_counts = dt.dt.hour.value_counts().reindex(range(24), fill_value=0)
    peak = hourly_counts.sort_values(ascending=False, kind="stable").head(3)
    lines.append("### 시간대별 청취 분포")
    lines.append(f"0~23시 추이: {_sparkline(list(hourly_counts.values))}  (왼쪽=0시 → 오른쪽=23시) · "
                 "가장 많이 듣는 시간: " + ", ".join(f"{int(h)}시({int(c)}회)" for h, c in peak.items()))
    lines.append(_table(["시간대", "재생 횟수", "비중"],
                        [[name, int(hourly_counts.loc[h0:h1 - 1].sum()), _pct(int(hourly_counts.loc[h0:h1 - 1].sum()), total_scrobbles)]
                         for name, h0, h1 in DAYPARTS]))
    lines.append("")

    # 8. 발매 연대 · 신곡 vs 구곡
    lines.extend(release_lines)

    # 9. 최근 트렌드
    discovery_timeline = get_discovery_timeline(df, category="track", limit=10)
    recent_focus = compute_recent_concentration(df, days=30, top_n=10)
    lines.append("## 9. 최근 트렌드")
    if discovery_timeline:
        lines.append("### 최근에 새로 발견한 트랙 Top 10 (최신순)")
        lines.append(_table(["트랙", "아티스트", "처음 청취일"],
                            [[item["name"], item.get("artist") or "-", item["first_listened"]] for item in discovery_timeline]))
        lines.append("")

    lines.append(
        f"### 최근 {recent_focus['days']}일 내 재생 비중이 가장 큰 아티스트/장르 "
        "(절대 순위가 아닌 최근 구간 내 집중도 기준)"
    )
    lines.append(f"기간: {recent_focus['window_range'][0]} ~ {recent_focus['window_range'][1]}, 총 {recent_focus['window_total_plays']}회 재생")
    lines.append("#### 아티스트")
    lines.append(_table(["아티스트", "재생 횟수", "구간 내 비중"],
                        [[a["name"], a["plays"], f"{a['share_pct']}%"] for a in recent_focus["top_artists"]]))
    lines.append("")
    lines.append("#### 장르")
    lines.append(_table(["태그", "가중치 점수", "구간 내 비중"],
                        [[t["name"], t["score"], f"{t['share_pct']}%"] for t in recent_focus["top_tags"]]))
    lines.append("")

    lines.extend(known_artists_block(history))
    lines.extend(analysis_request("all"))

    return "\n".join(lines)


def analysis_request(kind: str = "all", label: str | None = None, prev_label: str | None = None) -> list[str]:
    """
    프롬프트 맨 끝 "분석 요청" 블록. 원칙(근거 인용 · 불확실 분류 · 3단 구성 · 추측 금지)과 A~E 구조는 모든 프롬프트가 같고,
    kind(all / month / year / week)에 따라 B·C 가 가리키는 표와 추천 개수만 다르다. 이 블록은 프롬프트에 실제로 있는 섹션만 인용한다.
    """
    period = kind != "all"
    where = f"{label}" if label else "이 기간"
    vs = f"{prev_label}" if prev_label else "직전 기간"
    night = "새벽 장시간 재생은 자는 동안 켜져 있던 것일 수 있으니 감안하세요."
    out = [
        "## 분석 요청",
        "위 데이터는 규칙 기반으로 미리 계산된 수치입니다. 아래 원칙을 지켜 분석해 주세요.",
        "",
        "[원칙]",
        "1. 모든 주장은 표/수치를 근거로 인용하세요 (예: \"점유 +9.3pp\", \"재생 245회\").",
        "2. 기록이 일부 기간만 있다고 표시된 경우, 태그가 반영된 아티스트 비율이 낮은 경우, 표본이 작은 구간은 취향 변화로 단정하지 말고 \"불확실\"로 분류하세요.",
        "3. 각 결론을 [관찰(수치) / 해석 / 다른 해석 가능성] 3단으로 나눠 쓰세요.",
        "4. 데이터에 없는 사실(표에 없는 발매연도, 멤버, 가사 내용, 데이터에 없는 앨범명)은 추측하지 말고, 모르면 모른다고 쓰세요.",
        "",
        "[요청]",
    ]
    if kind == "week":
        out.append(f"A. 요약: {where} 한 주의 청취를 5줄 이내로 요약하고, 가장 특징적인 점 1개를 강조하세요. 요일별 표를 근거로 하루하루의 특징을 짧게 짚어도 좋습니다.")
    elif period:
        out.append(f"A. 취향 요약: {where}의 취향을 5줄 이내로 요약하고, {vs}과 달라진 점 중 가장 특징적인 것 1개를 강조하세요.")
    else:
        out.append("A. 취향 요약: 상위 아티스트·장르·발매 연대를 근거로 5줄 이내로 요약하고, 가장 특징적인 점 1개를 강조하세요.")
    if period:
        out.append(f"B. 이동 방향: 순위 표의 '신규/복귀' 표시, 신규 발견 목록, 장르·언어권 비중 변화를 근거로 {vs} 대비 취향이 \"새 방향인지, 과거 회귀인지, 일시적 버스트인지\" 판정하고 확신도(높음/중간/낮음)를 붙이세요.")
        out.append(f"C. 청취 습관 진단: 청취량 흐름(몰아 들은 시기와 뜸했던 시기)과 시간대·세션 데이터를 근거로 강점 1개, 개선점 1개를 말해 주세요. {night}")
    else:
        out.append("B. 최근 이동 방향: 급상승/급하락, 이탈/재발견(생략된 경우 제외), 최근 집중도, 언어/지역권 추이, 기간별 장르 순위를 근거로 "
                   "\"새 방향인지, 과거 회귀인지, 일시적 버스트인지\" 판정하고 확신도(높음/중간/낮음)를 붙이세요.")
        out.append("C. 소비 방식 진단: 다양성 지표, 새로 만난 음악의 비중, 신곡·구곡 비중, 월별·요일별·시간대별 분포를 근거로 "
                   f"청취 습관의 강점 1개, 개선점 1개를 말해 주세요. {night}")
    n = {"month": "3~5명", "year": "5명", "week": "2~3명"}.get(kind, "3~5명")
    out.append(
        f"D. 비슷한 결의 아티스트 {n} 추천: 이 프롬프트에 등장한 아티스트와 '이미 들어 본 아티스트' 목록은 제외하세요. 각 추천마다 ① 어떤 수치(장르·집중도 등)와 연결되는지 1문장, "
        "② 어울리지 않을 수 있는 이유 1문장, ③ 처음 들어볼 곡이나 앨범은 확실히 알 때만 적으세요."
    )
    out.append("E. 추가로 있으면 분석이 더 정확해질 데이터 3가지를 제안하세요.")
    out.append("")
    out.append("답변은 A~E 순서로 써 주세요.")
    return out

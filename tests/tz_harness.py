"""시간대 회귀 안전망용 하니스: 합성 청취 기록으로 시간대에 영향받는 API·분석 함수를 모두 불러 결과를 해시로 모은다.
개인 데이터·네트워크는 쓰지 않는다 (임시 data 폴더, 빈 태그 캐시, 고정한 "오늘").
tests/test_timezone_golden.py 가 이 결과를 고정값(서울 기준, 시간대 설정 도입 전 코드에서 뽑음)과 비교한다.
"""

import hashlib
import json
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from fastapi.encoders import jsonable_encoder  # noqa: E402

TODAY = date(2026, 6, 15)
HEADER = "uts,utc_time,artist,album,track,source\n"

# KST 자정·월·연·주 경계 바로 앞뒤 (UTC 15:00 = KST 00:00)
BOUNDARY_UTC = [
    "2024-12-31 14:59:59", "2024-12-31 15:00:00",     # 2025-01-01 KST 경계
    "2025-02-28 14:59:59", "2025-02-28 15:00:00",     # 3월 경계
    "2025-06-14 14:59:59", "2025-06-14 15:00:00",     # 일요일→월요일(KST)
    "2026-03-31 14:59:59", "2026-03-31 15:00:00",
    "2026-06-14 14:59:59", "2026-06-14 15:00:00",     # TODAY 직전 월요일 00:00 KST
    "2026-06-15 03:30:00", "2026-06-15 14:59:59",
]
ARTISTS = ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]
ALBUMS = {"Alpha": ["Dawn", "Dusk"], "Bravo": ["Blue"], "Charlie": ["Cold", "Calm"], "Delta": ["Dry"], "Echo": ["Edge"]}


def make_rows():
    """결정적인 합성 기록 (임의성 없음). [(uts, utc_time, artist, album, track, source)]"""
    from datetime import datetime, timezone
    rows, seen = [], set()

    def add(uts, artist, album, track, source):
        if uts in seen:
            return
        seen.add(uts)
        rows.append((uts, datetime.fromtimestamp(uts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), artist, album, track, source))

    start = int(datetime(2024, 12, 20, tzinfo=timezone.utc).timestamp())
    n = 0
    uts = start
    while uts < int(datetime(2026, 6, 15, 14, tzinfo=timezone.utc).timestamp()):
        artist = ARTISTS[(n * 7 + n // 5) % len(ARTISTS)]
        albums = ALBUMS[artist]
        album = albums[(n // 3) % len(albums)]
        add(uts, artist, album, f"{artist[:2]} Song {(n // 2) % 9}", "BLA"[n % 3] if n % 11 else "A")
        uts += 3600 * (1 + (n * 5) % 37) + (n * 97) % 1800        # 시각이 하루 안에서 고르게 퍼진다
        n += 1
    for i, text in enumerate(BOUNDARY_UTC):
        uts = int(datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
        artist = ARTISTS[i % len(ARTISTS)]
        add(uts, artist, ALBUMS[artist][0], f"Edge {i % 4}", "L")
    rows.sort()
    return rows


def write_csv(folder: Path):
    lines = [HEADER.rstrip("\n")]
    for uts, utc_time, artist, album, track, source in make_rows():
        lines.append(f"{uts},{utc_time},{artist},{album},{track},{source}")
    (folder / "tester_scrobbles.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def digest(value) -> str:
    text = json.dumps(jsonable_encoder(value), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def collect() -> dict[str, str]:
    """{호출 이름: 결과 해시}. 호출이 예외를 던지면 'ERR:<예외 이름>' 을 담아 그것도 고정한다."""
    from app import data_file, main
    from app.analysis import favorites, fun_facts, recommend, selection, taste  # noqa: F401
    from app.lastfm import client

    out: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_csv(root)
        (root / "artists").mkdir()
        for artist in ARTISTS:                                      # 태그 캐시 (합성)
            slug = client._slugify(artist)
            (root / "artists" / f"{slug}.json").write_text(
                json.dumps([{"name": "rock" if artist < "C" else "jazz", "count": 100}, {"name": "indie", "count": 40}]), encoding="utf-8")
        from app import album_years
        from app.analysis import detail_extra
        meta = detail_extra.DetailMeta(                             # 상세의 캐시 조회: 실제 data 폴더 대신 빈 연도 캐시, 고정한 "오늘"
            years=album_years.AlbumYearLookup(root / "album_years.json", root / "album_years.txt"), today=lambda: TODAY)
        patches = [
            mock.patch.object(detail_extra, "_default", meta),
            mock.patch.object(main, "_year_lookup", meta.years),          # AI 프롬프트 8절(발매 연대)도 실제 data 폴더 대신 빈 연도 캐시
            mock.patch.object(main, "DATA_DIR", root),
            mock.patch.object(data_file, "_setting", return_value=None),
            mock.patch.object(main, "lastfm_username", return_value="tester"),
            mock.patch.object(client, "CACHE_DIR", root / "artists"),
            mock.patch.object(taste, "CACHE_DIR", root / "artists"),
        ]
        for p in patches:
            p.start()
        try:
            main._base_cache.update(sig=None, df=None)
            df_all = main.get_filtered_df(None, None)

            def record(name, fn):
                try:
                    out[name] = digest(fn())
                except Exception as e:                              # 오류도 고정해서 "조용히 달라짐"을 잡는다
                    out[name] = f"ERR:{type(e).__name__}"

            ranges = [("all", None, None), ("day", "2025-03-01", "2025-03-01"), ("span", "2025-12-31", "2026-03-01"),
                      ("recent", "2026-06-01", "2026-06-15")]
            for tag, s, e in ranges:
                record(f"stats[{tag}]", lambda: main.stats(s, e))
                record(f"cards[{tag}]", lambda: main.overview_cards(s, e))
                record(f"time[{tag}]", lambda: main.time_summary_endpoint(s, e))
                record(f"hourly[{tag}]", lambda: main.listening_hourly("plays", s, e))
                record(f"weekday[{tag}]", lambda: main.listening_weekday("plays", s, e))
                record(f"monthly[{tag}]", lambda: main.listening_monthly("plays", s, e))
                record(f"yearly[{tag}]", lambda: main.listening_yearly("plays", s, e))
                record(f"daily[{tag}]", lambda: main.listening_daily("plays", s, e))
                record(f"leaders[{tag}]", lambda: main.overview_monthly_leaders(s, e, "plays"))
                record(f"top[{tag}]", lambda: main.music_top("artist", 20, "plays", s, e))
                record(f"discovery[{tag}]", lambda: main.discovery_summary(s, e))
                record(f"timeline[{tag}]", lambda: main.discovery_timeline("track", 50, s, e))
                record(f"diversity[{tag}]", lambda: main.diversity(s, e))
                record(f"race[{tag}]", lambda: main.race("artist", "month", 5, 0, s, e))
                record(f"tags[{tag}]", lambda: main.taste_tag_distribution(s, e))
                record(f"tagevo[{tag}]", lambda: main.taste_evolution(s, e, "fixed"))
                record(f"tagevo-dyn[{tag}]", lambda: main.taste_evolution(s, e, "dynamic"))
                record(f"aiprompt[{tag}]", lambda: main.ai_prompt(s, e))
                record(f"lib-artist[{tag}]", lambda: main.library_artist("Alpha", s, e))
                record(f"lib-album[{tag}]", lambda: main.library_album("Dawn", "Alpha", s, e))
                record(f"lib-track[{tag}]", lambda: main.library_track("Al Song 1", "Alpha", 0, 50, "", s, e))
                record(f"consistency[{tag}]", lambda: main.music_consistency("track", 3, 3, 50, "even", s, e))
            for day in ("2025-03-01", "2025-02-28", "2026-06-15", "2024-12-31", "2025-01-01"):
                record(f"day[{day}]", lambda: main.listening_day(day, None, None))
            for period, anchor in (("week", "2026-06-15"), ("week", None), ("month", "2026-03"), ("month", None),
                                   ("year", "2025"), ("year", None), ("all", None)):
                record(f"report[{period},{anchor}]", lambda: main.report_card(period, anchor))
                record(f"period[{period},{anchor}]", lambda: main.ai_prompt_period(period, anchor))
            for period in ("week", "month", "year"):
                record(f"periods[{period}]", lambda: main.ai_prompt_periods(period))
            record("facts", lambda: fun_facts.build_facts(df_all, TODAY, words=["song"]))
            record("recommend", lambda: recommend.build_recommendations(df_all, today=TODAY.isoformat(), salt=0))
            items = selection.normalize_items([{"kind": "artist", "name": "Alpha"}, {"kind": "album", "name": "Dawn", "artist": "Alpha"}])
            record("selection-summary", lambda: selection.summarize(df_all, items))
            record("selection-csv", lambda: selection.export_csv(df_all, items))
            record("selection-prompt", lambda: selection.build_selection_prompt(df_all, items))
        finally:
            for p in reversed(patches):
                p.stop()
            main._base_cache.update(sig=None, df=None)
    return out


if __name__ == "__main__":
    print(json.dumps(collect(), indent=1, sort_keys=True))

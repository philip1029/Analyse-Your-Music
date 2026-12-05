"""analysis.detail_extra (곡·앨범·아티스트 상세에 덧붙이는 정보) 테스트. 합성 데이터만 쓰고 네트워크·실제 캐시는 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

from app.analysis import detail_extra as dx  # noqa: E402
from app.analysis.library import album_detail, artist_detail, track_detail  # noqa: E402

TODAY = date(2026, 6, 15)


class FakeYears:
    def __init__(self, table):
        self.table = table

    def get(self, artist, album):
        return self.table.get((artist, album))


def meta(years=None, tags=None):
    tags = tags or {}
    return dx.DetailMeta(years=FakeYears(years or {}), tags=lambda a: tags.get(a, []), today=lambda: TODAY)


def frame(rows):
    """rows: (utc_time, artist, album, track[, source])"""
    return pd.DataFrame(
        [{"utc_time": r[0], "artist": r[1], "album": r[2], "track": r[3], "source": r[4] if len(r) > 4 else "L"} for r in rows]
    )


def kst_of(*times):
    return dx.local_times(pd.DataFrame({"utc_time": list(times)}))


class ByYearTest(unittest.TestCase):
    def rank_fn(self, sub, mine):
        # 그 해 df 에서 이 대상의 순위를 계산하는 흉내: 해 안의 재생 수 순위
        n = len(mine)
        counts = sub["artist"].value_counts()
        return {"plays": int((counts > n).sum()) + 1, "total": int(len(counts))}

    def test_this_and_last_year_with_rank_inside_the_year(self):
        df = frame([
            ("2026-03-01 00:00:00", "A", "x", "t1"), ("2026-03-02 00:00:00", "A", "x", "t1"),
            ("2026-03-03 00:00:00", "B", "x", "t2"),
            ("2025-05-01 00:00:00", "A", "x", "t1"),
            ("2025-05-02 00:00:00", "B", "x", "t2"), ("2025-05-03 00:00:00", "B", "x", "t2"),
        ])
        rows = df[df["artist"] == "A"]
        out = dx.by_year(df, rows, self.rank_fn, TODAY)
        self.assertEqual(out, [{"year": 2026, "plays": 2, "rank": 1, "total": 2}, {"year": 2025, "plays": 1, "rank": 2, "total": 2}])

    def test_year_without_plays_is_left_out_and_nothing_gives_empty_list(self):
        df = frame([("2024-01-01 00:00:00", "A", "x", "t1")])
        self.assertEqual(dx.by_year(df, df, self.rank_fn, TODAY), [])
        df2 = frame([("2025-02-01 00:00:00", "A", "x", "t1")])
        self.assertEqual([y["year"] for y in dx.by_year(df2, df2, self.rank_fn, TODAY)], [2025])

    def test_year_is_cut_in_the_configured_timezone(self):
        # UTC 2025-12-31 16:00 는 서울 2026-01-01 01:00 → 올해(2026)로 센다. 반대로 UTC 2026-12-31 16:00 은 서울 2027 이라 올해가 아니다.
        df = frame([("2025-12-31 16:00:00", "A", "x", "t1"), ("2026-12-31 16:00:00", "A", "x", "t1"), ("2025-12-31 14:00:00", "A", "x", "t1")])
        out = dx.by_year(df, df, self.rank_fn, TODAY)
        self.assertEqual([(y["year"], y["plays"]) for y in out], [(2026, 1), (2025, 1)])


class PeakDayTest(unittest.TestCase):
    def test_most_played_day_ties_go_to_earlier_day(self):
        k = kst_of("2026-01-05 00:00:00", "2026-01-05 01:00:00", "2026-01-09 00:00:00", "2026-01-09 02:00:00", "2026-01-10 00:00:00")
        self.assertEqual(dx.peak_day(k), {"date": "2026-01-05", "plays": 2})

    def test_none_when_every_day_has_a_single_play(self):
        self.assertIsNone(dx.peak_day(kst_of("2026-01-05 00:00:00", "2026-01-06 00:00:00")))

    def test_day_is_cut_in_the_configured_timezone(self):
        # UTC 15:30 와 16:30 는 서울에서 모두 다음 날이라 한 날로 센다
        k = kst_of("2026-01-05 15:30:00", "2026-01-05 16:30:00")
        self.assertEqual(dx.peak_day(k), {"date": "2026-01-06", "plays": 2})


class ComebackTest(unittest.TestCase):
    def test_longest_gap_and_return_date(self):
        k = kst_of("2026-01-01 03:00:00", "2026-01-03 03:00:00", "2026-06-03 03:00:00", "2026-06-04 03:00:00")
        self.assertEqual(dx.comeback(k), {"gap_days": 151, "from": "2026-01-03", "returned": "2026-06-03"})

    def test_equal_gaps_pick_the_more_recent(self):
        k = kst_of("2026-01-01 03:00:00", "2026-04-11 03:00:00", "2026-07-20 03:00:00")      # 100일, 100일
        out = dx.comeback(k)
        self.assertEqual((out["gap_days"], out["returned"]), (100, "2026-07-20"))

    def test_short_gap_or_single_day_is_none(self):
        self.assertIsNone(dx.comeback(kst_of("2026-01-01 03:00:00", "2026-03-01 03:00:00")))     # 59일 < 90일
        self.assertIsNone(dx.comeback(kst_of("2026-01-01 03:00:00", "2026-01-01 05:00:00")))
        self.assertEqual(dx.comeback(kst_of("2026-01-01 03:00:00", "2026-04-01 03:00:00"))["gap_days"], 90)      # 정확히 기준값이면 포함

    def test_threshold_is_visible_constant(self):
        self.assertEqual(dx.COMEBACK_GAP_DAYS, 90)


class DistributionTest(unittest.TestCase):
    def test_weekday_and_hour_follow_configured_timezone(self):
        # 2026-01-05(월) UTC 15:00 = 서울 2026-01-06(화) 00:00 / 2026-01-05 UTC 00:00 = 서울 월요일 09시
        d = dx.distribution(kst_of("2026-01-05 15:00:00", "2026-01-05 00:00:00", "2026-01-05 00:30:00"))
        self.assertEqual(len(d["weekday"]), 7)
        self.assertEqual(len(d["hours"]), 24)
        self.assertEqual((d["weekday"][0], d["weekday"][1]), (2, 1))
        self.assertEqual((d["hours"][0], d["hours"][9]), (1, 2))
        self.assertEqual(sum(d["weekday"]), 3)
        self.assertEqual(sum(d["hours"]), 3)


class SourcesTest(unittest.TestCase):
    def test_counts_by_source_most_first(self):
        df = frame([("2026-01-01 00:00:00", "A", "x", "t", s) for s in ["L", "A", "A", "B"]])
        self.assertEqual(dx.sources(df), {"A": 2, "L": 1, "B": 1})

    def test_empty_when_column_missing_or_blank(self):
        df = frame([("2026-01-01 00:00:00", "A", "x", "t")]).drop(columns="source")
        self.assertEqual(dx.sources(df), {})
        blank = frame([("2026-01-01 00:00:00", "A", "x", "t", None), ("2026-01-02 00:00:00", "A", "x", "t", "")])
        self.assertEqual(dx.sources(blank), {})


class SharesTest(unittest.TestCase):
    def test_album_share_of_artist_plays(self):
        albums = [{"name": "a", "count": 6}, {"name": "b", "count": 2}]
        dx.album_share(albums, 10)                    # 나머지 2는 앨범 이름이 없는 재생
        self.assertEqual([a["share"] for a in albums], [0.6, 0.2])
        empty = [{"name": "a", "count": 0}]
        dx.album_share(empty, 0)
        self.assertEqual(empty[0]["share"], 0.0)

    def test_track_share_against_most_played_and_full_listens(self):
        tracks = [{"count": 10}, {"count": 5}, {"count": 4}]
        self.assertEqual(dx.track_shares(tracks), 4)
        self.assertEqual([t["share"] for t in tracks], [1.0, 0.5, 0.4])

    def test_single_or_no_track_has_no_full_listens(self):
        one = [{"count": 3}]
        self.assertIsNone(dx.track_shares(one))
        self.assertEqual(one[0]["share"], 1.0)
        self.assertIsNone(dx.track_shares([]))


class CachedInfoTest(unittest.TestCase):
    def test_year_info(self):
        m = meta(years={("A", "x"): {"year": 1975, "src": "musicbrainz"}, ("A", "nodata"): {"year": None, "src": None}})
        self.assertEqual(dx.year_info(m, "A", "x"), {"year": 1975, "year_src": "musicbrainz"})
        for artist, album in [("A", "nodata"), ("A", "unknown"), (None, "x"), ("A", None)]:
            self.assertEqual(dx.year_info(m, artist, album), {"year": None, "year_src": None})

    def test_album_duration_sums_known_tracks_only(self):
        self.assertEqual(dx.album_duration([{"duration": 100}, {"duration": None}, {"duration": 50}]), {"duration_total": 150, "duration_known": 2})
        self.assertEqual(dx.album_duration([{"duration": None}]), {"duration_total": None, "duration_known": 0})
        self.assertEqual(dx.album_duration([]), {"duration_total": None, "duration_known": 0})

    def test_tags_top_five_by_count_without_case_duplicates(self):
        tags = [{"name": n, "count": c} for n, c in [("rock", 50), ("Rock", 40), ("psych", 90), ("a", 1), ("b", 2), ("c", 3), ("d", 4)]]
        out = dx.artist_tags(meta(tags={"A": tags}), "A")
        self.assertEqual([t["name"] for t in out], ["psych", "rock", "d", "c", "b"])
        self.assertEqual(dx.artist_tags(meta(), "nobody"), [])

    def test_read_tags_reads_cache_file_only_and_tolerates_missing_or_broken(self):
        with tempfile.TemporaryDirectory() as d:
            ok, broken, odd = Path(d) / "ok.json", Path(d) / "broken.json", Path(d) / "odd.json"
            ok.write_text(json.dumps([{"name": "post-punk", "count": 100}, {"noname": 1}]), encoding="utf-8")
            broken.write_text("{not json", encoding="utf-8")
            odd.write_text('{"a": 1}', encoding="utf-8")
            paths = {"ok": ok, "broken": broken, "odd": odd, "missing": Path(d) / "none.json"}
            with mock.patch("app.lastfm.client._cache_path", side_effect=lambda a: paths[a]):
                self.assertEqual(dx._read_tags("ok"), [{"name": "post-punk", "count": 100}])
                for key in ("broken", "odd", "missing"):
                    self.assertEqual(dx._read_tags(key), [])


def detail_frame():
    return frame([
        # Pink: 앨범 W(곡 a 3번, b 1번), 앨범 X(곡 c 1번). 2026: a 2번, 2025: 나머지
        ("2026-03-01 00:00:00", "Pink", "W", "a", "A"), ("2026-03-02 00:00:00", "Pink", "W", "a", "A"),
        ("2025-04-01 00:00:00", "Pink", "W", "a", "L"), ("2025-04-01 01:00:00", "Pink", "W", "b", "L"),
        ("2025-05-01 00:00:00", "Pink", "X", "c", "L"),
        ("2026-03-05 00:00:00", "Other", "Z", "z", "L"),
    ])


class DetailIntegrationTest(unittest.TestCase):
    META_YEARS = {("Pink", "W"): {"year": 1975, "src": "musicbrainz"}}

    def setUp(self):
        self.df = detail_frame()
        self.meta = meta(years=self.META_YEARS, tags={"Pink": [{"name": "prog", "count": 90}]})

    def test_artist_detail_adds_fields_and_keeps_old_ones(self):
        d = artist_detail(self.df, "Pink", self.meta)
        for old in ("name", "rank", "scrobbles", "seconds", "first_played", "last_played", "monthly", "albums_count", "tracks_count", "albums", "tracks"):
            self.assertIn(old, d)
        self.assertEqual(d["scrobbles"], 5)
        self.assertEqual([(a["name"], a["count"], a["share"]) for a in d["albums"]], [("W", 4, 0.8), ("X", 1, 0.2)])
        self.assertEqual([(y["year"], y["plays"], y["rank"]) for y in d["by_year"]], [(2026, 2, 1), (2025, 3, 1)])
        self.assertEqual(d["tags"], [{"name": "prog", "count": 90}])
        self.assertEqual(d["sources"], {"L": 3, "A": 2})
        self.assertEqual(len(d["weekday"]), 7)
        self.assertEqual(d["peak_day"], {"date": "2025-04-01", "plays": 2})
        self.assertEqual(d["comeback"], {"gap_days": 304, "from": "2025-05-01", "returned": "2026-03-01"})

    def test_album_detail_adds_completion_year_and_duration(self):
        d = album_detail(self.df, "Pink", "W", self.meta)
        self.assertEqual(d["scrobbles"], 4)
        self.assertEqual({t["name"]: t["share"] for t in d["tracks"]}, {"a": 1.0, "b": 0.333})
        self.assertEqual(d["full_listens"], 1)
        self.assertEqual((d["year"], d["year_src"]), (1975, "musicbrainz"))
        self.assertEqual(d["duration_known"], 0)                    # 이 테스트는 길이 캐시가 없는 합성 곡
        self.assertEqual([(y["year"], y["plays"]) for y in d["by_year"]], [(2026, 2), (2025, 2)])
        self.assertEqual(d["sources"], {"L": 2, "A": 2})
        self.assertIsNone(album_detail(self.df, "Pink", "Nope", self.meta))

    def test_track_detail_extra_only_on_first_page(self):
        first = track_detail(self.df, "Pink", "a", 0, 2, None, self.meta)
        self.assertEqual((first["year"], first["scrobbles"]), (1975, 3))
        self.assertEqual([(y["year"], y["plays"]) for y in first["by_year"]], [(2026, 2), (2025, 1)])
        self.assertEqual(first["peak_day"], None)                  # 하루 최다 1번
        self.assertEqual(first["sources"], {"A": 2, "L": 1})
        later = track_detail(self.df, "Pink", "a", 2, 2, None, self.meta)
        for k in ("by_year", "peak_day", "comeback", "weekday", "hours", "sources", "year"):
            self.assertNotIn(k, later)
        self.assertEqual(len(later["plays"]), 1)                    # 기존 필드(재생 목록 페이지)는 그대로

    def test_track_scoped_to_album_counts_scoped_rows_but_year_plays_use_whole_track(self):
        df = pd.concat([self.df, frame([("2026-04-01 00:00:00", "Pink", "Best Of", "a")])], ignore_index=True)
        d = track_detail(df, "Pink", "a", 0, 50, "Best Of", self.meta)
        self.assertEqual(d["scrobbles"], 1)                         # 앨범에서 들은 기록만
        self.assertEqual(d["sources"], {"L": 1})
        self.assertEqual([(y["year"], y["plays"]) for y in d["by_year"]], [(2026, 3), (2025, 1)])      # 순위와 같은 기준인 곡 전체
        self.assertEqual(d["year"], None)                           # Best Of 의 연도는 캐시에 없음

    def test_empty_caches_give_empty_extras_not_errors(self):
        d = artist_detail(self.df, "Other", meta())
        self.assertEqual(d["tags"], [])
        self.assertEqual(d["by_year"][0]["year"], 2026)
        a = album_detail(self.df, "Other", "Z", meta())
        self.assertEqual((a["year"], a["year_src"], a["full_listens"]), (None, None, None))


if __name__ == "__main__":
    unittest.main()

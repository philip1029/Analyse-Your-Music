"""청취 스타일 리포트(취향 라벨, 새로 만난 음악, 연속 청취일) 테스트 (합성 데이터, 네트워크 없음)."""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

from app.analysis import period_report as pr  # noqa: E402


def rows(spec):
    """spec: [(날짜 'YYYY-MM-DD', 서울 시각 시, 아티스트, 곡)] → 스크로블 프레임."""
    out = []
    for day, hour, artist, track in spec:
        utc = pd.Timestamp(f"{day} {hour:02d}:00:00", tz="Asia/Seoul").tz_convert("UTC")
        out.append({"utc_time": utc.strftime("%Y-%m-%d %H:%M:%S"), "artist": artist, "album": f"{artist} Album", "track": track, "source": "L"})
    return pd.DataFrame(out)


def january_and_february():
    spec = []
    for d in range(1, 32):                              # 1월: 하루 2곡, 모두 아티스트 Old
        spec += [(f"2025-01-{d:02d}", 21, "Old", f"O{d}a"), (f"2025-01-{d:02d}", 22, "Old", f"O{d}b")]
    for d in range(1, 29):                              # 2월: 하루 2곡, 같은 곡 반복 + 3일엔 새 아티스트
        spec += [(f"2025-02-{d:02d}", 23, "Old", "Same"), (f"2025-02-{d:02d}", 23, "New" if d % 7 == 0 else "Old", "Same2" if d % 7 else "NewSong")]
    return rows(spec)


class RangeReportTest(unittest.TestCase):
    def build(self, df, start=None, end=None):
        return pr.build_range_report(df, start, end)

    def test_month_range_counts_and_kind(self):
        r = self.build(january_and_february(), "2025-02-01", "2025-02-28")
        self.assertEqual((r["scrobbles"], r["days"], r["active_days"], r["kind"]), (56, 28, 28, "month"))

    def test_kind_follows_range_length(self):
        df = january_and_february()
        self.assertEqual(self.build(df, "2025-02-03", "2025-02-09")["kind"], "week")
        self.assertEqual(self.build(df, "2025-01-01", "2025-02-28")["kind"], "month")      # 59일
        self.assertEqual(self.build(df)["kind"], "all")

    def test_first_period_has_no_discovery(self):
        r = self.build(january_and_february(), "2025-01-01", "2025-01-31")
        self.assertIsNone(r["discoveries"])           # 기록이 이 기간부터면 전부 새것이라 말하지 않는다
        self.assertIsNone(r["taste"]["novelty"])

    def test_discoveries_are_artists_never_heard_before(self):
        r = self.build(january_and_february(), "2025-02-01", "2025-02-28")
        self.assertEqual(r["discoveries"]["artists"], 1)
        self.assertEqual(r["discoveries"]["top"], [{"name": "New", "count": 4}])
        self.assertEqual(r["discoveries"]["tracks"], 3)          # 1월에 없던 곡: Same, Same2, NewSong

    def test_streak_counts_consecutive_days_only(self):
        df = rows([(f"2025-03-{d:02d}", 20, "A", f"s{d}") for d in (1, 2, 3, 5, 6, 7, 8, 9, 20)] + [("2025-03-31", 20, "A", "x")])
        r = self.build(df, "2025-03-01", "2025-03-31")
        self.assertEqual(r["streak"], {"days": 5, "start": "2025-03-05", "end": "2025-03-09"})
        self.assertEqual((r["active_days"], r["days"]), (10, 31))

    def test_empty_range_is_an_error(self):
        with self.assertRaises(ValueError):
            self.build(january_and_february(), "2030-01-01", "2030-01-31")
        with self.assertRaises(ValueError):
            self.build(january_and_february().iloc[0:0])


class TasteLabelTest(unittest.TestCase):
    def label(self, spec, before=None, period="month", first="2025-03-01", last="2025-03-31"):
        cur = rows(spec)
        cur["datetime_kst"] = pd.to_datetime(cur["utc_time"], utc=True).dt.tz_convert("Asia/Seoul")
        b = rows(before) if before else cur.iloc[0:0].copy()
        if before:
            b["datetime_kst"] = pd.to_datetime(b["utc_time"], utc=True).dt.tz_convert("Asia/Seoul")
        tz = "Asia/Seoul"
        return pr.taste_label(cur, b, pd.Timestamp(first, tz=tz), pd.Timestamp(last, tz=tz), period)

    def test_too_few_plays_is_withheld(self):
        t = self.label([("2025-03-01", 20, "A", "x")] * 5)
        self.assertFalse(t["ready"])
        self.assertIsNone(t["title"])

    def test_repeat_listener_even_days(self):
        spec = [(f"2025-03-{d:02d}", 20, "A", "same") for d in range(1, 32)]
        t = self.label(spec)
        self.assertEqual(t["title"], "꾸준한 반복 감상형")
        self.assertAlmostEqual(t["repeat_ratio"], 1 - 1 / 31, places=3)
        self.assertEqual((t["daypart"], t["persona"]), ("저녁·밤", "저녁·밤 리스너"))

    def test_explorer_who_binges_on_few_days(self):
        spec = [(f"2025-03-{d:02d}", 3, "A", f"t{d}-{i}") for d in (1, 2) for i in range(20)]
        t = self.label(spec)
        self.assertEqual(t["title"], "몰아 듣는 탐색형")
        self.assertEqual(t["persona"], "새벽 리스너")

    def test_no_dominant_daypart_means_all_day(self):
        spec = [(f"2025-03-{d:02d}", h, "A", f"t{d}-{h}") for d in range(1, 32) for h in (2, 8, 14, 20)]
        self.assertEqual(self.label(spec)["persona"], "하루 종일 듣는 리스너")

    def test_novelty_counts_artists_new_to_the_period(self):
        spec = [(f"2025-03-{d:02d}", 20, "New" if d <= 12 else "Old", f"t{d}") for d in range(1, 32)]
        before = [("2025-02-01", 20, "Old", "o")]
        t = self.label(spec, before)
        self.assertAlmostEqual(t["novelty"], 12 / 31, places=3)
        self.assertEqual(t["novel_trait"], "새 음악 탐험")
        self.assertIsNone(self.label(spec)["novelty"])                 # 이전 기록이 없으면 말하지 않는다

    def test_thresholds_exist_for_every_period(self):
        for p in ("week", "month", "year", "all"):
            for key in ("repeat", "even", "novel"):
                hi, lo = pr.THRESHOLDS[p][key]
                self.assertGreater(hi, lo)


if __name__ == "__main__":
    unittest.main()

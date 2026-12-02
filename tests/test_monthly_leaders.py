"""analysis.monthly_leaders (달마다 1위 아티스트) 테스트. 합성 데이터만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

from app.analysis.monthly_leaders import monthly_leaders  # noqa: E402


def frame(rows):
    """rows: (utc_time, artist, dur_sec). dur_sec 열을 미리 넣어 두면 attach_durations 가 길이 사전을 읽지 않는다."""
    return pd.DataFrame([{"utc_time": t, "artist": a, "track": f"t{i}", "dur_sec": d} for i, (t, a, d) in enumerate(rows)])


class MonthlyLeadersTest(unittest.TestCase):
    def test_leader_is_the_most_played_artist_of_each_month_in_order(self):
        df = frame(
            [("2026-01-05 03:00:00", "A", 200)] * 3 + [("2026-01-06 03:00:00", "B", 200)]
            + [("2026-02-05 03:00:00", "B", 200)] * 2 + [("2026-02-06 03:00:00", "A", 200)]
        )
        out = monthly_leaders(df)
        self.assertEqual([(r["month"], r["name"], r["count"], r["month_plays"]) for r in out], [("2026-01", "A", 3, 4), ("2026-02", "B", 2, 3)])
        self.assertEqual(out[0]["seconds"], 600)

    def test_tie_goes_to_longer_listening_time_then_name(self):
        df = frame([("2026-03-01 00:00:00", "Short", 100), ("2026-03-02 00:00:00", "Long", 900)])
        self.assertEqual(monthly_leaders(df)[0]["name"], "Long")                      # 횟수가 같으면 들은 시간이 긴 쪽
        df2 = frame([("2026-03-01 00:00:00", "Beta", 100), ("2026-03-02 00:00:00", "Alpha", 100)])
        self.assertEqual(monthly_leaders(df2)[0]["name"], "Alpha")                    # 그래도 같으면 이름순

    def test_time_metric_ranks_by_listening_time_first(self):
        # 긴 곡 1번(20분) vs 짧은 곡 3번(9분): 횟수로는 Pop, 시간으로는 Epic
        df = frame([("2026-04-01 00:00:00", "Epic", 1200)] + [("2026-04-02 00:00:00", "Pop", 180)] * 3)
        self.assertEqual(monthly_leaders(df, "plays")[0]["name"], "Pop")
        self.assertEqual(monthly_leaders(df, "time")[0]["name"], "Epic")

    def test_month_is_kst_and_empty_artists_are_ignored(self):
        # UTC 1월 31일 16:00 = KST 2월 1일 01:00 → 2월로 센다
        df = frame([("2026-01-31 16:00:00", "A", 100), ("2026-01-15 00:00:00", "", 100)])
        self.assertEqual([(r["month"], r["name"]) for r in monthly_leaders(df)], [("2026-02", "A")])

    def test_empty_frame_gives_empty_list(self):
        self.assertEqual(monthly_leaders(frame([]).iloc[0:0].assign(artist=pd.Series(dtype=str))), [])


if __name__ == "__main__":
    unittest.main()

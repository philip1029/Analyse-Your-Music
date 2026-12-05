"""고유 아티스트 수: 아티스트가 빈 기록은 아티스트 한 명으로 세지 않는다 (요약 카드·이정표·Replay·AI 프롬프트가 같은 숫자를 보게).
실행: python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401

from app import main  # noqa: E402
from app.analysis.keys import unique_artists  # noqa: E402


def frame():
    rows = [("2026-03-01 00:00:00", "A", "x", "t1"), ("2026-03-01 01:00:00", "B", "x", "t2"),
            ("2026-03-01 02:00:00", "", "y", "t3"), ("2026-03-01 03:00:00", "", "", "t4"), ("2026-03-01 04:00:00", "A", "x", "t1")]
    return pd.DataFrame([{"uts": i, "utc_time": r[0], "artist": r[1], "album": r[2], "track": r[3], "source": "L"} for i, r in enumerate(rows)])


class UniqueArtistsTest(unittest.TestCase):
    def test_blank_artist_is_not_counted(self):
        self.assertEqual(unique_artists(frame()), 2)
        self.assertEqual(frame()["artist"].nunique(), 3)             # 예전 계산: 빈 칸이 한 명으로 세어졌다

    def test_nan_blank_and_empty_frame(self):
        df = frame()
        df.loc[2, "artist"] = None
        self.assertEqual(unique_artists(df), 2)
        self.assertEqual(unique_artists(df.iloc[0:0]), 0)

    def test_stats_endpoint_matches_overview_card(self):
        df = frame()
        with mock.patch.object(main, "get_filtered_df", return_value=df):
            self.assertEqual(main.stats(None, None)["unique_artists"], 2)

    def test_ai_prompt_uses_the_same_count(self):
        from app.analysis.ai_prompt import build_ai_prompt
        text = build_ai_prompt(frame())
        self.assertIn("고유 아티스트 수: 2명", text)


if __name__ == "__main__":
    unittest.main()

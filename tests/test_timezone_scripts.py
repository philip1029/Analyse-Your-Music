"""정리 스크립트의 날짜 기준이 .env 의 TIMEZONE 을 따르는지 (서울이면 예전과 같은 값) 확인한다. 합성 값만 쓰고 파일·네트워크는 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import dedupe_al_doubles as al  # noqa: E402
import dedupe_apple_twins as twins  # noqa: E402
import export_listenbrainz as ex  # noqa: E402
import fill_apple_gaps as gaps  # noqa: E402
import fill_local_plays as local  # noqa: E402
from app import timeutil  # noqa: E402

LAST_SECOND_OF_DEC31_KST = 1735657199      # 2024-12-31 23:59:59 KST = 14:59:59 UTC
FIRST_SECOND_OF_JAN01_KST = 1735657200     # 2025-01-01 00:00:00 KST


class ScriptDayTest(unittest.TestCase):
    def use(self, name):
        patcher = mock.patch.dict(os.environ, {"TIMEZONE": name})
        patcher.start()
        self.addCleanup(patcher.stop)
        timeutil.reset()
        self.addCleanup(timeutil.reset)

    def test_seoul_values_are_the_same_as_before_the_setting_existed(self):
        self.use("Asia/Seoul")
        self.assertEqual(al.kst_day(LAST_SECOND_OF_DEC31_KST), "2024-12-31")
        self.assertEqual(al.kst_day(FIRST_SECOND_OF_JAN01_KST), "2025-01-01")
        self.assertEqual(twins._kst(LAST_SECOND_OF_DEC31_KST), "2024-12-31 23:59:59")
        self.assertEqual(local._kst(FIRST_SECOND_OF_JAN01_KST), "2025-01-01 00:00")
        self.assertEqual(gaps._kst(FIRST_SECOND_OF_JAN01_KST), "2025-01-01 00:00")
        self.assertEqual(ex._kst_day("2025-01-01"), FIRST_SECOND_OF_JAN01_KST)
        self.assertEqual(timeutil.day_end_uts("2025-01-01"), FIRST_SECOND_OF_JAN01_KST + 86399)

    def test_scripts_follow_the_configured_timezone(self):
        self.use("UTC")
        self.assertEqual(al.kst_day(FIRST_SECOND_OF_JAN01_KST), "2024-12-31")        # UTC 로는 아직 12월 31일
        self.assertEqual(twins._kst(FIRST_SECOND_OF_JAN01_KST), "2024-12-31 15:00:00")
        self.assertEqual(local._kst(FIRST_SECOND_OF_JAN01_KST), "2024-12-31 15:00")
        self.assertEqual(gaps._kst(FIRST_SECOND_OF_JAN01_KST), "2024-12-31 15:00")
        self.assertEqual(ex._kst_day("2025-01-01"), 1735689600)                      # UTC 자정
        self.use("America/New_York")
        self.assertEqual(ex._kst_day("2025-01-01"), 1735707600)                      # 뉴욕 자정 = UTC 05:00

    def test_export_range_end_covers_the_whole_last_day_even_on_dst_days(self):
        self.use("America/New_York")
        start, end = ex._kst_day("2026-03-08"), timeutil.day_end_uts("2026-03-08") + 1
        self.assertEqual(end - start, 23 * 3600)                                     # 서머타임 시작일은 23시간
        self.assertEqual(end, ex._kst_day("2026-03-09"))


if __name__ == "__main__":
    unittest.main()

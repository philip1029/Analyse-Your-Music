"""backend/app/timeutil.py (날짜를 가르는 시간대 하나의 기준) 테스트. 임시 .env 만 쓰고 네트워크는 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import pandas as pd  # noqa: E402

from app import env_config, timeutil  # noqa: E402

UTC_2025_01_01 = 1735689600          # 2025-01-01 00:00:00 UTC = 2025-01-01 09:00 KST
KST_2025_01_01 = UTC_2025_01_01 - 9 * 3600


class TzCase(unittest.TestCase):
    """각 테스트가 환경 변수·.env 를 마음대로 바꿔도 다른 테스트에 남지 않게 한다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self.addCleanup(self.tmp.cleanup)
        patch_env = mock.patch.dict(os.environ, {}, clear=False)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        patch_path = mock.patch.object(timeutil, "ENV_PATH", self.env)
        patch_path.start()
        self.addCleanup(patch_path.stop)
        os.environ.pop("TIMEZONE", None)
        os.environ.pop("TZ", None)
        timeutil.reset()
        self.addCleanup(timeutil.reset)

    def use(self, name):
        os.environ["TIMEZONE"] = name
        timeutil.reset()


class ResolutionTest(TzCase):
    def test_environment_variable_wins_over_env_file(self):
        self.env.write_text("TIMEZONE=Europe/Paris\n")
        self.use("Asia/Tokyo")
        self.assertEqual(timeutil.tz_name(), "Asia/Tokyo")

    def test_env_file_is_used_when_no_environment_variable(self):
        self.env.write_text("TIMEZONE=Europe/Paris\n")
        self.assertEqual(timeutil.tz_name(), "Europe/Paris")

    def test_empty_value_means_unset_and_falls_back_to_the_computers_zone(self):
        self.env.write_text("TIMEZONE=\n")
        os.environ["TIMEZONE"] = "  "
        os.environ["TZ"] = "Asia/Seoul"
        timeutil.reset()
        self.assertEqual(timeutil.tz_name(), "Asia/Seoul")

    def test_system_zone_from_TZ_variable(self):
        os.environ["TZ"] = "America/New_York"
        timeutil.reset()
        self.assertEqual(timeutil.tz_name(), "America/New_York")

    def test_unknown_name_is_an_error_that_says_how_to_fix_it(self):
        for bad in ("Mars/Base", "KST-9", "seoul time"):
            self.use(bad)
            with self.assertRaises(timeutil.TimezoneError) as ctx:
                timeutil.tz_name()
            self.assertIn("TIMEZONE", str(ctx.exception))
            self.assertIn("Asia/Seoul", str(ctx.exception))

    def test_value_is_remembered_until_reset(self):
        self.use("Asia/Seoul")
        self.assertEqual(timeutil.tz_name(), "Asia/Seoul")
        os.environ["TIMEZONE"] = "UTC"
        self.assertEqual(timeutil.tz_name(), "Asia/Seoul")           # 서버가 켜져 있는 동안은 바뀌지 않는다
        timeutil.reset()
        self.assertEqual(timeutil.tz_name(), "UTC")

    def test_config_status_reports_the_timezone(self):
        self.use("Asia/Tokyo")
        with mock.patch.object(env_config, "ENV_PATH", self.env):
            self.assertEqual(env_config.get_config_status()["timezone"], "Asia/Tokyo")


class LabelsTest(TzCase):
    def test_korea_keeps_the_existing_wording(self):
        self.use("Asia/Seoul")
        self.assertEqual((timeutil.plain(), timeutil.describe(), timeutil.short()), ("한국 시간", "한국 시간(KST)", "KST"))

    def test_other_zones_use_their_name(self):
        self.use("America/New_York")
        self.assertEqual((timeutil.plain(), timeutil.describe(), timeutil.short()),
                         ("America/New_York 시간대", "America/New_York 시간대", "America/New_York"))


class ConversionTest(TzCase):
    def test_seoul_day_boundaries(self):
        self.use("Asia/Seoul")
        self.assertEqual(timeutil.day_of(KST_2025_01_01 - 1), "2024-12-31")
        self.assertEqual(timeutil.day_of(KST_2025_01_01), "2025-01-01")
        self.assertEqual(timeutil.format_uts(KST_2025_01_01 - 1), "2024-12-31 23:59:59")
        self.assertEqual(timeutil.day_start_uts("2025-01-01"), KST_2025_01_01)
        self.assertEqual(timeutil.day_end_uts("2025-01-01"), KST_2025_01_01 + 86399)
        self.assertEqual(timeutil.from_uts(KST_2025_01_01).tzinfo.key, "Asia/Seoul")

    def test_same_instant_is_a_different_day_in_other_zones(self):
        instant = KST_2025_01_01                                      # 서울 2025-01-01 00:00 = UTC 2024-12-31 15:00
        self.use("UTC")
        self.assertEqual(timeutil.day_of(instant), "2024-12-31")
        self.use("America/Los_Angeles")
        self.assertEqual(timeutil.format_uts(instant), "2024-12-31 07:00:00")

    def test_daylight_saving_days_are_not_24_hours_long(self):
        self.use("America/New_York")
        for day, hours in (("2026-03-08", 23), ("2026-11-01", 25), ("2026-06-15", 24)):
            span = timeutil.day_end_uts(day) + 1 - timeutil.day_start_uts(day)
            self.assertEqual(span, hours * 3600, day)
            self.assertEqual(timeutil.day_of(timeutil.day_start_uts(day)), day)
            self.assertEqual(timeutil.day_of(timeutil.day_end_uts(day)), day)

    def test_today_follows_the_configured_zone(self):
        self.use("Pacific/Kiritimati")                                # UTC+14: 거의 항상 UTC 보다 하루 앞
        ahead = timeutil.today()
        self.use("Pacific/Pago_Pago")                                 # UTC-11
        behind = timeutil.today()
        self.assertGreaterEqual((ahead - behind).days, 1)

    def test_pandas_series_conversion(self):
        series = pd.to_datetime(pd.Series(["2024-12-31 14:59:59", "2024-12-31 15:00:00"]), utc=True)
        self.use("Asia/Seoul")
        self.assertEqual(list(timeutil.to_local(series).dt.strftime("%Y-%m-%d")), ["2024-12-31", "2025-01-01"])
        self.use("UTC")
        self.assertEqual(list(timeutil.to_local(series).dt.strftime("%Y-%m-%d")), ["2024-12-31", "2024-12-31"])


class ServerStartupTest(unittest.TestCase):
    def test_server_refuses_to_start_with_a_bad_timezone_and_says_why(self):
        env = {k: v for k, v in os.environ.items() if k != "TIMEZONE"}
        env["TIMEZONE"] = "Mars/Base"
        out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'backend'); from app import main"],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("Mars/Base", out.stderr)
        self.assertIn("TIMEZONE", out.stderr)


if __name__ == "__main__":
    unittest.main()

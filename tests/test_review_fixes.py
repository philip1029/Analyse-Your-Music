"""리뷰(docs/project-review-2026-12-02.md)에서 고친 것들의 회귀 테스트: 데이터 파일 찾기, Last.fm 유저네임, 전처리 상태 자동 생성,
CSV 쓰기 잠금, 서버의 외부 호출 차단. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

import csv_backup  # noqa: E402
import preprocess as pp  # noqa: E402
from app import data_file, env_config  # noqa: E402


class DataFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        patcher = mock.patch.object(data_file, "_setting", return_value=None)
        self.setting = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_none_when_empty(self):
        self.assertIsNone(data_file.find_scrobble_csv(self.dir))

    def test_single_file(self):
        (self.dir / "me_scrobbles.csv").write_text("uts\n")
        self.assertEqual(data_file.find_scrobble_csv(self.dir).name, "me_scrobbles.csv")
        self.assertEqual(pp.find_data_csv(self.dir).name, "me_scrobbles.csv")      # 스크립트도 같은 규칙

    def test_two_files_is_an_error_not_a_silent_pick(self):
        (self.dir / "a_scrobbles.csv").write_text("uts\n")
        (self.dir / "b_scrobbles.csv").write_text("uts\n")
        with self.assertRaises(data_file.DataFileError) as cm:
            data_file.find_scrobble_csv(self.dir)
        self.assertIn("DATA_CSV", str(cm.exception))

    def test_data_csv_setting_picks_one(self):
        (self.dir / "a_scrobbles.csv").write_text("uts\n")
        (self.dir / "b_scrobbles.csv").write_text("uts\n")
        self.setting.return_value = "b_scrobbles.csv"
        self.assertEqual(data_file.find_scrobble_csv(self.dir).name, "b_scrobbles.csv")
        self.setting.return_value = "missing.csv"
        with self.assertRaises(data_file.DataFileError):
            data_file.find_scrobble_csv(self.dir)


class LastfmUsernameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        patcher = mock.patch.object(env_config, "ENV_PATH", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_os_username_is_ignored(self):
        self.env.write_text("LASTFM_API_KEY=k\n")
        with mock.patch.dict(os.environ, {"USERNAME": "windows-login"}, clear=False):
            os.environ.pop("LASTFM_USERNAME", None)
            self.assertIsNone(env_config.lastfm_username())

    def test_new_name_then_old_name_from_env_file(self):
        self.env.write_text("USERNAME=old\n")
        with mock.patch.dict(os.environ, {"USERNAME": "windows-login"}, clear=False):
            os.environ.pop("LASTFM_USERNAME", None)
            self.assertEqual(env_config.lastfm_username(), "old")
            self.env.write_text("USERNAME=old\nLASTFM_USERNAME=new\n")
            self.assertEqual(env_config.lastfm_username(), "new")

    def test_save_moves_old_key(self):
        self.env.write_text("USERNAME=old\n")
        with mock.patch.dict(os.environ, {}, clear=False):
            env_config.save_config(None, "fresh")
            text = self.env.read_text()
            self.assertIn("LASTFM_USERNAME='fresh'", text)
            self.assertNotIn("USERNAME=old", text)


class PreprocessStateTest(unittest.TestCase):
    def test_initial_state_marks_existing_baseline_as_done(self):
        rows = [{"uts": "100", "source": "L"}, {"uts": "300", "source": "B"}, {"uts": "500", "source": "A"}]
        self.assertEqual(pp.initial_state(rows), {"frozen_through_uts": 300, "provisional_through_uts": 300, "apple_log_end_uts": None})

    def test_unknown_tracks_policy(self):
        with mock.patch.object(pp, "setting", return_value=None):
            self.assertEqual(pp.unknown_tracks_policy(), "skip")
        with mock.patch.object(pp, "setting", return_value="JUDGE"):
            self.assertEqual(pp.unknown_tracks_policy(), "judge")

    def test_missing_state_is_created_on_apply_and_history_is_not_judged(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            rows = [(1_000_000 + 200 * i, "Loop") for i in range(3)]             # 예전 기록 (반복 런)
            lines = ["uts,utc_time,artist,album,track,source"] + [f"{u},,Ar,Al,{t},L" for u, t in rows]
            (d / "me_scrobbles.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            env = {**os.environ, "DATA_CSV": "", "APPLE_ACTIVITY_DIR": ""}
            out = subprocess.run([sys.executable, str(ROOT / "scripts" / "preprocess.py"), "--data-dir", str(d), "--apply", "--json", "--no-api"],
                                 capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn('"removed": 0', out.stdout)
            self.assertTrue((d / "preprocess_state.json").exists())


class DataLockTest(unittest.TestCase):
    def test_second_holder_waits_then_times_out(self):
        with tempfile.TemporaryDirectory() as d:
            holder = subprocess.Popen([sys.executable, "-c", textwrap.dedent(f"""
                import sys, time
                sys.path.insert(0, {str(ROOT / 'scripts')!r})
                from csv_backup import data_lock
                with data_lock({d!r}):
                    print("held", flush=True)
                    time.sleep(3)
            """)], stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "held")
                start = time.monotonic()
                with self.assertRaises(csv_backup.DataLockTimeout):
                    with csv_backup.data_lock(d, timeout=0.5):
                        pass
                self.assertGreaterEqual(time.monotonic() - start, 0.4)
            finally:
                holder.wait(timeout=10)
                holder.stdout.close()
            with csv_backup.data_lock(d, timeout=1):           # 풀린 뒤에는 바로 잡힌다
                with csv_backup.data_lock(d, timeout=1):       # 같은 스레드에서 다시 잡아도 막히지 않는다
                    pass


if __name__ == "__main__":
    unittest.main()


class SecurityTest(unittest.TestCase):
    def setUp(self):
        from app import security
        self.s = security

    def test_local_page_can_read_and_write(self):
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173", "http://[::1]:5173"):
            self.assertTrue(self.s.origin_allowed(origin, lan=False), origin)
            self.assertIsNone(self.s.check_request("POST", "127.0.0.1:8000", origin, "same-site", lan=False))

    def test_other_website_cannot_write(self):
        self.assertEqual(self.s.check_request("POST", "localhost:8000", "https://evil.example", "cross-site", lan=False)[0], 403)
        self.assertEqual(self.s.check_request("DELETE", "localhost:8000", "null", None, lan=False)[0], 403)
        self.assertEqual(self.s.check_request("POST", "localhost:8000", None, "cross-site", lan=False)[0], 403)

    def test_other_website_reading_is_left_to_cors(self):
        self.assertIsNone(self.s.check_request("GET", "localhost:8000", "https://evil.example", "cross-site", lan=False))
        self.assertFalse(self.s.origin_allowed("https://evil.example", lan=False))
        self.assertFalse(self.s.origin_allowed("http://localhost.evil.example", lan=False))

    def test_dns_rebinding_host_is_rejected(self):
        self.assertEqual(self.s.check_request("GET", "evil.example:8000", None, None, lan=False)[0], 400)

    def test_scripts_without_origin_pass(self):
        self.assertIsNone(self.s.check_request("POST", "127.0.0.1:8000", None, None, lan=False))

    def test_lan_mode(self):
        phone = "http://192.168.0.12:5173"
        self.assertFalse(self.s.origin_allowed(phone, lan=False))
        self.assertTrue(self.s.origin_allowed(phone, lan=True))
        self.assertTrue(self.s.origin_allowed("http://macbook.local:5173", lan=True))
        self.assertIsNone(self.s.check_request("POST", "192.168.0.5:8000", phone, "same-site", lan=True))
        self.assertEqual(self.s.check_request("GET", "192.168.0.5:8000", None, None, lan=False)[0], 400)
        self.assertFalse(self.s.origin_allowed("http://8.8.8.8:5173", lan=True))
        self.assertFalse(self.s.origin_allowed("http://172.32.0.1:5173", lan=True))

    def test_cors_regex_matches_whole_origin(self):
        import re
        rx = self.s.origin_regex(False)
        self.assertIsNotNone(re.fullmatch(rx, "http://localhost:5173"))
        self.assertIsNone(re.fullmatch(rx, "http://localhost:5173.evil.example"))

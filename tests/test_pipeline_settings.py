"""정리 파이프라인 기준값 설정(backend/app/pipeline_settings.py) 테스트. 임시 폴더만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

from app import pipeline_settings as ps  # noqa: E402
import pipeline_harness as ph  # noqa: E402

# 설정 모듈을 만들기 전에 코드에 박혀 있던 값 (이 값이 바뀌면 파이프라인 결과가 바뀐다 — 일부러 바꿀 때만 고친다)
LEGACY = {
    "context_seconds": 7200, "clash_tolerance": 3, "max_loop_gap_seconds": 3600, "duration_tolerance_seconds": 2, "log_rules": 1,
    "al_hold_window": 1800, "al_edge": 5, "al_claim": 60, "apple_session_pos_tol_ms": 3000, "apple_session_time_gap_sec": 1800,
    "local_play_gap_s": 30, "local_play_default_duration_s": 240, "apple_twins_max_gap": 120,
}


class ParseTest(unittest.TestCase):
    def test_defaults_are_exactly_the_values_that_were_hard_coded_before(self):
        self.assertEqual(ps.DEFAULTS, LEGACY)

    def test_file_overrides_only_the_keys_it_names(self):
        values, problems = ps.parse("# 주석\nclash_tolerance = 5   # 뒤 주석\n\nal_claim=90\n")
        self.assertEqual(problems, [])
        self.assertEqual((values["clash_tolerance"], values["al_claim"]), (5, 90))
        self.assertEqual({k: v for k, v in values.items() if k not in ("clash_tolerance", "al_claim")},
                         {k: v for k, v in LEGACY.items() if k not in ("clash_tolerance", "al_claim")})

    def test_bad_lines_are_ignored_with_a_message_and_defaults_stay(self):
        text = "no equals sign\nmystery_key = 3\nclash_tolerance = abc\nal_claim = 99999999\ncontext_seconds = 1.5\nlog_rules = 0\n"
        values, problems = ps.parse(text)
        self.assertEqual(len(problems), 5)
        self.assertEqual({k: values[k] for k in ("clash_tolerance", "al_claim", "context_seconds")},
                         {"clash_tolerance": 3, "al_claim": 60, "context_seconds": 7200})
        self.assertEqual(values["log_rules"], 0)                        # 올바른 줄은 적용된다

    def test_load_without_a_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ps.load(Path(d) / "missing.txt"), LEGACY)

    def test_shipped_description_file_lists_every_key_with_its_default_commented_out(self):
        text = (ROOT / "config" / "defaults" / "pipeline.txt").read_text(encoding="utf-8")
        values, problems = ps.parse(text)
        self.assertEqual((problems, values), ([], LEGACY))              # 주석 처리돼 있어서 아무것도 바꾸지 않는다
        for key, default in LEGACY.items():
            self.assertIn(f"# {key} = {default}", text)


class ScriptsFollowTheFileTest(unittest.TestCase):
    def test_scripts_read_data_rules_pipeline_txt(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "pipeline.txt").write_text("clash_tolerance = 5\nal_claim = 90\napple_twins_max_gap = 45\nlocal_play_gap_s = 10\n", encoding="utf-8")
            env = {**os.environ, "AYM_RULES_DIR": d}
            code = ("import sys; sys.path.insert(0, 'scripts'); import preprocess, dedupe_al_doubles, dedupe_apple_twins, fill_local_plays, build_apple_sessions;"
                    "print(preprocess.CLASH_TOLERANCE, dedupe_al_doubles.CLAIM, dedupe_apple_twins.DEFAULT_MAX_GAP, fill_local_plays.GAP_S, "
                    "preprocess.CONTEXT_SECONDS, build_apple_sessions.POS_TOL_MS)")
            out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(out.stdout.split(), ["5", "90", "45", "10", "7200", "3000"], out.stderr)

    def test_log_rules_off_stops_the_apple_log_from_removing_scrobbles(self):
        on, off = ph.collect(), ph.collect("log_rules = 0\n")
        removed = lambda r: next(v for k, v in r.items() if k == "new:preprocess_removed.csv").split(":")[0]
        self.assertEqual(removed(on), "6")
        self.assertNotEqual(removed(on), removed(off))                  # 로그 규칙을 끄면 로그로 판정하던 제거가 줄어든다
        self.assertLess(int(removed(off)), int(removed(on)))


if __name__ == "__main__":
    unittest.main()

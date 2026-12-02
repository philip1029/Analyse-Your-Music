"""전체 정리 파이프라인 골든 테스트 (handoff 작업 8): 합성 L+B+A+M 기록과 합성 Apple 로그를 앱의 새로고침 순서
(전처리 → 아티스트 통일 → 제목 통일 → A/L 이중 기록 정리)대로 임시 폴더에서 돌린 결과가 고정값(tests/golden/pipeline.json)과
같은지 본다. 규칙·기준값을 일부러 바꿨다면 `python3 tests/pipeline_harness.py > tests/golden/pipeline.json` 으로 다시 뽑고,
무엇이 왜 달라졌는지 커밋 메시지에 적는다. 개인 data/·.env·config 는 쓰지 않고 네트워크도 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import pipeline_harness as ph  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "pipeline.json"


# 파이프라인 스크립트가 만들거나 고치는 파일만 본다 (앱 서버가 켜져 있으면 서버가 data/ 의 다른 파일을 쓸 수 있어 폴더 전체를 보면 흔들린다)
SCRIPT_OUTPUTS = ("scrobbles.lock", "artist_canonical.txt", "preprocess_", "artist_normalize_", "title_normalize_", "al_double_")


def snapshot(folder: Path) -> dict:
    out = {}
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        if p.is_file() and (rel.startswith("rules/") or rel.startswith(SCRIPT_OUTPUTS)):
            out[rel] = (p.stat().st_size, p.stat().st_mtime_ns)
    return out


class PipelineGoldenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real = ROOT / "data"
        cls.before = snapshot(real) if real.exists() else {}
        cls.result = ph.collect()
        cls.after = snapshot(real) if real.exists() else {}

    def test_matches_the_golden_values(self):
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        changed = sorted(k for k in set(golden) | set(self.result) if golden.get(k) != self.result.get(k))
        self.assertEqual(changed, [], f"파이프라인 결과가 달라진 항목: {changed}")

    def test_every_step_succeeds(self):
        self.assertEqual({k: v for k, v in self.result.items() if k.endswith(":exit") and v != 0}, {})
        self.assertEqual([k for k, v in self.result.items() if str(v).startswith("ERR")], [])

    def test_personal_data_folder_is_untouched(self):
        changed = sorted(k for k in set(self.before) | set(self.after) if self.before.get(k) != self.after.get(k))
        self.assertEqual(changed, [], f"테스트 도중 개인 data/ 의 파일이 바뀌었어요(잠금 파일 포함). 앱 서버가 켜져 있으면 서버가 쓴 것일 수도 있어요: {changed}")

    def test_readable_outcome_of_the_synthetic_scenario(self):
        """고정값이 왜 그런지 사람이 읽을 수 있게: 규칙이 지금 이렇게 판정한다는 것."""
        rows = [tuple(r[1:]) for r in self.result["_rows_after"]]            # (아티스트, 앨범, 곡, 소스)
        loop = [r for r in rows if r[2] == "Loop Song"]
        self.assertEqual(len(loop), 1)                                       # 같은 곡 6번 반복 스캔은 1번만 남는다
        dawn = [r[3] for r in rows if r[2] == "Dawn Song"]
        self.assertEqual(dawn, ["A"])                                        # A+L 이중 기록은 Apple 을 남기고 L 을 지운다
        self.assertIn(("Charlie", "Cold", "Live Bootleg", "L"), rows)        # L 에만 있는 곡은 진짜 기록이라 남는다
        self.assertIn(("Alpha", "Dusk", "Dusk Song", "M"), rows)             # 추정(M)은 건드리지 않는다
        self.assertNotIn("BRAVO", {r[0] for r in rows})                      # 표기는 스크로블(L) 쪽으로 통일
        self.assertIn(("Bravo", "Blue", "Blue Hour", "A"), rows)
        self.assertEqual(sum(1 for r in rows if r[3] == "B"), 2)             # B 는 기준 기록이라 남는다
        self.assertIn("scrobbles.lock", self.result["_files"])               # 잠금 파일은 처리하는 폴더 옆(임시 폴더)에 놓인다


if __name__ == "__main__":
    unittest.main()

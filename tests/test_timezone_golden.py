"""시간대 설정 도입 전후로 서울 기준 결과가 하나도 바뀌지 않는지 보는 회귀 안전망 (handoff 작업 3).
tests/tz_harness.py 가 합성 청취 기록으로 API·분석 함수 100여 개를 불러 결과 해시를 모은다. 고정값 tests/golden/tz_seoul.json 은
시간대 설정을 넣기 *전* 코드(서울 고정)에서 뽑은 것이다 (단 "facts" 한 줄은 2026-12-03 Did you know 3종 제거 때 의도적으로 다시 뽑았고, 2026-12-05 Did you know 사실에 눌러 열 이름 목록(refs)을 *추가*하며 다시 뽑았다: refs 를 빼면 해시가 이전과 같다. 나머지 114개는 그대로다). 2026-12-05 상세(/api/library/*)에 by_year·peak_day·comeback·weekday·hours·sources·tags·year·full_listens 등 필드를 *추가*하며 lib-artist/album/track 10개를 다시 뽑았다: 추가한 필드를 빼면 해시가 이전과 같다. 2026-12-06 AI 프롬프트 개편(옛 Last.fm 표기 정리, 데이터 신뢰도·발매 연대·이미 들어 본 아티스트 목록 추가,
순위 표 합치기, 짧은 기간의 5·6절 생략)으로 aiprompt[*]·period[*]·selection-prompt 11개를 다시 뽑았다: 프롬프트 글이 바뀐 것이고 다른 104개는 그대로다. 하니스는 PYTHONHASHSEED=0 인 별도 프로세스로 돈다
(AI 프롬프트의 동점 순서가 해시 시드에 따라 달라지기 때문). 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "tests" / "tz_harness.py"
GOLDEN = ROOT / "tests" / "golden" / "tz_seoul.json"


def run_harness(timezone: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "TIMEZONE"}
    env["PYTHONHASHSEED"] = "0"
    if timezone is not None:
        env["TIMEZONE"] = timezone
    out = subprocess.run([sys.executable, str(HARNESS)], env=env, capture_output=True, text=True, check=True, timeout=180)
    return json.loads(out.stdout)


class SeoulUnchangedTest(unittest.TestCase):
    def test_seoul_results_match_pre_change_golden(self):
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        now = run_harness("Asia/Seoul")
        self.assertEqual(sorted(now), sorted(golden), "호출 목록이 달라졌어요")
        changed = sorted(name for name in golden if now[name] != golden[name])
        self.assertEqual(changed, [], f"서울 기준 결과가 바뀐 호출 {len(changed)}개: {changed}")

    def test_golden_covers_the_endpoints_and_has_no_errors(self):
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(golden), 100)
        self.assertEqual([k for k, v in golden.items() if v.startswith("ERR")], [])


class SettingIsHonoredTest(unittest.TestCase):
    """TIMEZONE 을 바꾸면 날짜·시간대에 묶인 결과는 달라지고, 시간대와 무관한 결과는 그대로여야 한다."""

    @classmethod
    def setUpClass(cls):
        cls.seoul = json.loads(GOLDEN.read_text(encoding="utf-8"))
        cls.utc = run_harness("UTC")
        cls.newyork = run_harness("America/New_York")

    def differing(self, other):
        return sorted(name for name in self.seoul if self.seoul[name] != other[name])

    def test_time_bound_results_change_under_utc(self):
        changed = self.differing(self.utc)
        for name in ("hourly[all]", "weekday[all]", "monthly[all]", "daily[all]", "day[2025-03-01]", "day[2025-02-28]",
                     "stats[day]", "leaders[all]", "race[all]", "lib-artist[all]", "facts", "selection-csv", "report[month,2026-03]",
                     "period[year,2025]", "aiprompt[all]"):
            self.assertIn(name, changed, f"{name} 가 UTC 에서도 서울과 같아요 (설정이 적용되지 않았을 수 있어요)")
        self.assertGreaterEqual(len(changed), 40)

    def test_time_independent_results_stay_the_same(self):
        for other in (self.utc, self.newyork):
            for name in ("stats[all]", "diversity[all]", "tags[all]", "recommend"):         # 전체 합계·분포: 날짜 구분과 무관
                self.assertEqual(self.seoul[name], other[name], name)

    def test_new_york_runs_without_errors_and_differs_from_seoul_and_utc(self):
        self.assertEqual([k for k, v in self.newyork.items() if v.startswith("ERR")], [])
        self.assertNotEqual(self.newyork["hourly[all]"], self.seoul["hourly[all]"])
        self.assertNotEqual(self.newyork["hourly[all]"], self.utc["hourly[all]"])

    def test_filter_range_uses_the_configured_day(self):
        # 같은 날짜 문자열("2025-03-01")이라도 시간대에 따라 가리키는 24시간이 다르다
        self.assertNotEqual(self.seoul["stats[day]"], self.utc["stats[day]"])


if __name__ == "__main__":
    unittest.main()

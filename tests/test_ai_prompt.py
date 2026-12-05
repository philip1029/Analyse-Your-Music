"""전체 기간 AI 프롬프트(build_ai_prompt)와 공용 블록 테스트: 기록 소개·출처 표기, 데이터 신뢰도, 순위 표, 기간이 짧을 때 5·6절 생략,
처음 들은 것(전체 기록 기준), 발매 연대·신곡 비중(8절), 이미 들어 본 아티스트 목록, 분석 요청 문구. 합성 데이터만 쓰고 네트워크를 쓰지 않는다.

    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seoul_tz  # noqa: E402,F401  (서울 기준 날짜로 고정)
from app.analysis import ai_prompt, ai_prompt_period, selection, taste  # noqa: E402
from app.analysis import library as lib  # noqa: E402
from app.analysis import listening_time as lt  # noqa: E402
from app.lastfm import durations as d  # noqa: E402

ALBUM = {"Alpha": "Old Album", "Beta": "New Album", "Gamma": "Mystery", "Tyler, The Creator": "Wolf", "Newbie": "Debut"}
YEARS = {"Old Album": 1975, "New Album": 2025, "Wolf": 2013, "Debut": 2025}


class FakeYears:
    """album_years.AlbumYearLookup 대역: get(artist, album) -> {"year": ...} 또는 None."""

    def get(self, artist, album):
        year = YEARS.get(album)
        return {"year": year, "src": "mb"} if year else None


def history() -> pd.DataFrame:
    """2025-01-01 ~ 2025-04-20 매일 Alpha·Beta·Gamma, Tyler 는 1월에 5번, Newbie 는 4월에 처음."""
    rows = []
    sources = ["L", "B", "A", "M"]
    for i, day in enumerate(pd.date_range("2025-01-01", "2025-04-20", freq="D")):
        for h, artist in enumerate(["Alpha", "Beta", "Gamma"]):
            rows.append({"utc_time": f"{day:%Y-%m-%d} {3 + h:02d}:00:00", "artist": artist, "album": ALBUM[artist],
                         "track": f"{artist} Song {i % 3}", "source": sources[(i + h) % 4]})
    for k in range(5):
        rows.append({"utc_time": f"2025-01-{10 + k:02d} 05:00:00", "artist": "Tyler, The Creator", "album": "Wolf", "track": "Answer", "source": "L"})
    for k in range(4):
        rows.append({"utc_time": f"2025-04-{10 + k:02d} 06:00:00", "artist": "Newbie", "album": "Debut", "track": "First", "source": "B"})
    return pd.DataFrame(rows)


def between(df: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    t = pd.to_datetime(df["utc_time"])
    return df[(t >= start) & (t < end)].reset_index(drop=True)


class AiPromptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        path = root / d.CACHE_NAME
        d.save_cache(path, {d.cache_key("Alpha", "Alpha Song 0"): {"sec": 600, "src": "apple", "tried": 1}})
        lookup = d.DurationLookup(path)
        tags = root / "artists"
        tags.mkdir()
        for artist, tag in [("Alpha", "rock"), ("Beta", "jazz"), ("Gamma", "rock")]:
            (tags / f"{taste._slugify(artist)}.json").write_text(json.dumps([{"name": tag, "count": 100}]), encoding="utf-8")
        self.patches = [mock.patch.object(lt, "durations", lookup), mock.patch.object(lib, "durations", lookup),
                        mock.patch.object(taste, "CACHE_DIR", tags)]
        for p in self.patches:
            p.start()
        self.hist = history()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def build(self, df=None, **kw):
        return ai_prompt.build_ai_prompt(self.hist if df is None else df, **kw)

    # 0. 옛 표기
    def test_intro_and_tag_wording_are_current(self):
        text = self.build(year_lookup=FakeYears())
        self.assertIn(ai_prompt.DATA_INTRO, text)
        self.assertNotIn("Last.fm 청취 기록", text)
        self.assertNotIn("Last.fm 기준", text)
        self.assertNotIn("Taste 탭", text)
        self.assertIn(ai_prompt.TAG_BASIS, text)

    def test_source_note_counts_every_source(self):
        note = ai_prompt.source_note(self.hist)
        for label in ("Apple 재생 로그(A)", "Last.fm(L)", "ListenBrainz(B)", "로컬 파일 재생 추정(M)"):
            self.assertIn(label, note)
        self.assertEqual(ai_prompt.source_note(self.hist.drop(columns=["source"])), "기록 출처: 정보 없음")

    def test_period_and_selection_prompts_use_the_shared_wording(self):
        res = ai_prompt_period.build_period_prompt(self.hist, "month", "2025-03")
        self.assertIn("ListenBrainz(B)", res["prompt"])
        self.assertIn("로컬 파일 재생 추정(M)", res["prompt"])
        self.assertNotIn("Last.fm 태그 기준", res["prompt"])
        self.assertIn("## 참고: 이미 들어 본 아티스트", res["prompt"])
        sel = selection.build_selection_prompt(self.hist, [{"kind": "artist", "name": "Alpha"}])["prompt"]
        self.assertIn(ai_prompt.DATA_INTRO, sel)
        self.assertIn("- 장르 태그: rock", sel)

    # 1절 데이터 신뢰도
    def test_reliability_block_lists_partial_months_and_coverage(self):
        text = self.build(year_lookup=FakeYears())
        self.assertIn("### 데이터 신뢰도", text)
        self.assertIn("2025-04 (20일치)", text)                 # 4월은 20일까지만 있다
        self.assertIn("앨범 발매연도를 아는 재생:", text)
        self.assertIn("장르 태그가 있는 아티스트: 3/5명", text)

    def test_partial_months(self):
        dt = pd.Series(pd.to_datetime(["2025-01-05 10:00", "2025-03-31 10:00"]))
        self.assertEqual(ai_prompt._partial_months(dt), {"2025-01": 27})
        one = pd.Series(pd.to_datetime(["2025-02-03", "2025-02-10"]))
        self.assertEqual(ai_prompt._partial_months(one), {"2025-02": 8})

    # 2절 순위: 재생 횟수 표에 청취 시간이 같이 붙는다
    def test_ranking_merges_plays_and_time(self):
        text = self.build()
        self.assertIn("## 2. 순위 (재생 횟수 기준, 청취 시간 함께)", text)
        self.assertIn("| 순위 | 아티스트 | 재생 횟수 | 청취 시간 |", text)
        self.assertNotIn("## 2-2.", text)

    # 4절 장르 순위: 달이 12개 이하면 월별, 위 3개 태그
    def test_tag_rank_table_is_by_month_with_top_tags(self):
        text = self.build()
        self.assertIn("### 월별 장르 순위", text)
        self.assertIn("| 2025-01 | rock (67%) | jazz (33%) | - |", text)

    def test_tag_rank_uses_quarters_for_long_ranges(self):
        df = self.hist.copy()
        df.loc[0, "utc_time"] = "2024-01-01 03:00:00"
        rows, unit = ai_prompt._tag_rank_rows(df, pd.to_datetime(df["utc_time"]).dt.tz_localize("UTC"))
        self.assertEqual(unit, "분기")
        self.assertEqual(rows[0][0], "2024-Q1")

    # 5·6절: 기간이 8주보다 짧으면 생략
    def test_short_range_skips_recent_vs_prior_sections(self):
        short = between(self.hist, "2025-04-01", "2025-04-21")
        text = self.build(short, history=self.hist)
        self.assertIn("(생략: 기간이", text)
        self.assertNotIn("### 아티스트 급상승 Top 10", text)
        self.assertIn("### 아티스트 급상승 Top 10", self.build())

    # 7절 새로 만난 음악: 처음 여부는 전체 기록으로 본다
    def test_discovery_uses_full_history(self):
        april = between(self.hist, "2025-04-01", "2025-04-21")
        text = self.build(april, history=self.hist)
        self.assertIn("이 기간에 처음 들은 것: 아티스트 1명, 앨범 1개, 곡 1개", text)       # Newbie 만 새로 들었다
        alone = self.build(april)                                                           # 전체 기록이 없으면 기간 안이 전부 '처음'
        self.assertIn("기간이 기록의 시작부터라", alone)

    def test_discovery_monthly_new_track_share(self):
        text = self.build()
        self.assertIn("월별 '그달 처음 들은 곡'의 재생 비중(%)", text)
        self.assertIn("값: [100, 0, 0, 6]", text)        # 1월은 전부 처음, 4월은 그달 처음 들은 Newbie 곡 4회 / 64회

    # 8절 발매 연대
    def test_release_section_with_years(self):
        text = self.build(year_lookup=FakeYears())
        self.assertIn("### 발매 연대별 재생", text)
        self.assertIn("| 1970s |", text)
        self.assertIn("| 2020s |", text)
        self.assertIn("| 들은 해 | 연도 아는 재생 | 발매 1년 이내 | 2~5년 | 6~20년 | 20년 초과 |", text)
        self.assertIn("| 2025년 |", text)
        self.assertNotIn("발매연도 데이터를 보유하고 있지 않아", text)

    def test_release_section_without_lookup_or_years(self):
        self.assertIn("앨범 발매연도 정보를 쓰지 않아", self.build())

        class NoYears:
            def get(self, artist, album):
                return None
        self.assertIn("발매연도를 아는 앨범의 재생이 없어", self.build(year_lookup=NoYears()))

    def test_release_section_marks_low_coverage_uncertain(self):
        class OnlyNewbie:
            def get(self, artist, album):
                return {"year": 2025} if album == "Debut" else None
        self.assertIn("'불확실'로 다뤄 주세요", self.build(year_lookup=OnlyNewbie()))

    # 추천에서 뺄 아티스트 목록
    def test_known_artists_block(self):
        block = ai_prompt.known_artists_block(self.hist)
        self.assertIn("3회 이상 들은 5명 중 재생 많은 순 5명", block[0])
        self.assertEqual(block[2], "Alpha; Beta; Gamma; Tyler, The Creator; Newbie")    # 동률은 이름순, 쉼표 든 이름은 그대로
        few = self.hist[self.hist["artist"].isin(["Newbie"])].head(2)
        self.assertEqual(ai_prompt.known_artists_block(few), [])

    def test_analysis_request_mentions_known_list_and_night_note(self):
        for kind in ("all", "month", "week", "year"):
            text = "\n".join(ai_prompt.analysis_request(kind, "라벨", "직전"))
            self.assertIn("'이미 들어 본 아티스트' 목록은 제외", text, kind)
            self.assertIn("자는 동안 켜져 있던 것일 수 있으니", text, kind)

    def test_prompt_has_no_function_text(self):
        text = self.build(year_lookup=FakeYears())
        self.assertNotIn("<function", text)
        self.assertNotIn("<lambda", text)
        self.assertNotIn("nan", text.replace("Banana", ""))


if __name__ == "__main__":
    unittest.main()

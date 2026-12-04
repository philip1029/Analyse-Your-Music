"""analysis.keys (아티스트+이름 집계 키) 테스트. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

from app.analysis.keys import key_series, resolve_all, resolve_keys, unique_count  # noqa: E402
from app.analysis.discovery import compute_discovery  # noqa: E402


def frame():
    return pd.DataFrame({
        "uts": [1, 2, 3, 4, 5],
        "utc_time": ["2026-01-01 00:00:00", "2026-01-02 00:00:00", "2026-02-01 00:00:00", "2026-02-02 00:00:00", "2026-02-03 00:00:00"],
        "artist": ["Melvins", "Radiohead", "Radiohead", "", None],
        "album": ["Melvins", "Kid A", "Kid A", "", "Solo"],
        "track": ["Untitled", "Untitled", "Untitled", "Intro", "Intro"],
    })


class KeysTest(unittest.TestCase):
    def test_same_title_different_artists_get_different_keys(self):
        k = key_series(frame(), "track")
        self.assertEqual(list(k), ["Melvins - Untitled", "Radiohead - Untitled", "Radiohead - Untitled", "Intro", "Intro"])

    def test_empty_name_becomes_empty_key_and_is_not_counted(self):
        df = frame()
        df.loc[0, "album"] = ""
        self.assertEqual(key_series(df, "album").iloc[0], "")
        self.assertEqual(unique_count(df, "album"), 2)      # "Radiohead - Kid A", "Solo"

    def test_unique_count_splits_same_title_by_artist(self):
        self.assertEqual(unique_count(frame(), "track"), 3)   # Melvins/Radiohead Untitled + Intro

    def test_artist_column_is_unchanged(self):
        self.assertEqual(list(key_series(frame(), "artist"))[:2], ["Melvins", "Radiohead"])

    def test_discovery_counts_second_artists_same_titled_track_as_new(self):
        d = compute_discovery(frame())
        self.assertEqual(d["track"]["total_new"], 3)
        self.assertEqual(d["track"]["months"], ["2026-01", "2026-02"])


def albums(*pairs):
    """(아티스트, 앨범) 쌍 목록으로 만든 데이터프레임."""
    return pd.DataFrame({"artist": [a for a, _ in pairs], "album": [b for _, b in pairs], "track": ["t"] * len(pairs)})


class CreditClusterTest(unittest.TestCase):
    def test_credit_variants_of_the_same_album_are_one_item(self):
        df = albums(*[("VISUAL ARTS / Key", "Air OST")] * 5, *[("LIA & VISUAL ARTS / Key", "Air OST")] * 3, ("riya & VISUAL ARTS / Key", "Air OST"))
        keys, reps = resolve_keys(df, "album")
        self.assertEqual(set(keys), {"VISUAL ARTS / Key - Air OST"})       # 가장 많이 쓰인 표기가 대표
        self.assertEqual(set(reps), {"VISUAL ARTS / Key"})
        self.assertEqual(unique_count(df, "album"), 1)

    def test_unrelated_artists_with_the_same_album_name_stay_separate(self):
        df = albums(("Jim O'Rourke", "Eureka"), ("Jim O'Rourke", "Eureka"), ("키노코 테이코쿠", "Eureka"))
        self.assertEqual(unique_count(df, "album"), 2)

    def test_feat_and_with_credits_join_the_main_artist(self):
        df = albums(("Kanye West", "College Dropout"), ("Twista, Kanye West & Jamie Foxx", "College Dropout"), ("Outkast", "Stankonia"), ("Outkast with Erykah Badu", "Stankonia"))
        self.assertEqual(unique_count(df, "album"), 2)

    def test_slash_without_spaces_is_not_a_separator(self):
        df = albums(("AC/DC", "Album"), ("DC", "Album"))
        self.assertEqual(unique_count(df, "album"), 2)

    def test_rows_without_artist_join_the_largest_cluster(self):
        df = albums(("Oasis", "Morning Glory"), ("Oasis", "Morning Glory"), ("Tim Buckley", "Morning Glory"), ("", "Morning Glory"))
        keys, _ = resolve_keys(df, "album")
        self.assertEqual(list(keys), ["Oasis - Morning Glory"] * 2 + ["Tim Buckley - Morning Glory", "Oasis - Morning Glory"])

    def test_titles_differing_only_by_case_or_spaces_are_one_item_with_the_most_used_spelling(self):
        df = albums(*[("A", "Tori no Uta")] * 3, ("A", "Tori no uta"), ("A", "Tori  no Uta"))
        keys, _, names = resolve_all(df, "album")
        self.assertEqual(set(keys), {"A - Tori no Uta"})
        self.assertEqual(set(names), {"Tori no Uta"})

    def test_names_made_only_of_punctuation_are_not_merged_together(self):
        df = albums(("A", "?"), ("A", "!!"))
        self.assertEqual(unique_count(df, "album"), 2)

    def test_nothing_but_empty_artists_keeps_plain_name(self):
        keys, reps = resolve_keys(albums(("", "Solo")), "album")
        self.assertEqual((list(keys), list(reps)), (["Solo"], [""]))


class MergeHistoryClusterTest(unittest.TestCase):
    """사용자가 병합한 이름(artist_merge.txt)의 크레딧 구성 요소를 기억해, 병합해도 같은 곡이 둘로 갈라지지 않는다."""

    def run_with_rules(self, text):
        old = os.environ.get("AYM_RULES_DIR")
        with tempfile.TemporaryDirectory() as d:
            if text is not None:
                (Path(d) / "artist_merge.txt").write_text(text, encoding="utf-8")
            os.environ["AYM_RULES_DIR"] = d
            try:
                df = albums(*[("Lia", "Air OST")] * 6, *[("VISUAL ARTS / Key", "Air OST")] * 2)
                return unique_count(df, "album")
            finally:
                if old is None:
                    os.environ.pop("AYM_RULES_DIR", None)
                else:
                    os.environ["AYM_RULES_DIR"] = old

    def test_without_history_the_merged_name_splits_from_the_original_credit(self):
        self.assertEqual(self.run_with_rules(None), 2)

    def test_merge_rule_keeps_both_spellings_as_one_item(self):
        self.assertEqual(self.run_with_rules("LIA & VISUAL ARTS / Key -> Lia\n"), 1)

    def test_chained_merge_rules_also_carry_over(self):
        self.assertEqual(self.run_with_rules("LIA & VISUAL ARTS / Key -> Lia 2\nLia 2 -> Lia\n"), 1)

    def test_merged_targets_follow_chains_and_select_rows_finds_old_names(self):
        from app.analysis.library import select_rows
        old = os.environ.get("AYM_RULES_DIR")
        with tempfile.TemporaryDirectory() as d:
            rules_dir = Path(d) / "rules"
            rules_dir.mkdir()
            (rules_dir / "artist_merge.txt").write_text("LIA & V / K -> Lia 2\n", encoding="utf-8")
            (Path(d) / "artist_canonical.txt").write_text("Lia 2 -> Lia\n", encoding="utf-8")      # 자동 정리 목록은 규칙 폴더 옆(data/)에 있다
            os.environ["AYM_RULES_DIR"] = str(rules_dir)
            try:
                from app.analysis.keys import merged_targets
                self.assertEqual(merged_targets("LIA & V / K"), ["Lia", "Lia 2"])
                df = albums(*[("Lia", "Air OST")] * 3)
                df["track"] = "Song"
                self.assertEqual(len(select_rows(df, "track", "LIA & V / K", "Song")), 3)      # 병합 전 이름으로 찾아도 병합된 이름의 행
                self.assertEqual(len(select_rows(df, "track", "Nobody", "Song")), 0)
            finally:
                if old is None:
                    os.environ.pop("AYM_RULES_DIR", None)
                else:
                    os.environ["AYM_RULES_DIR"] = old


if __name__ == "__main__":
    unittest.main()

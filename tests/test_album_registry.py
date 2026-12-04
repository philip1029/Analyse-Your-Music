"""album_registry (MusicBrainz 에 등록된 이름 맞추기) 테스트. 네트워크 없이 가짜 MusicBrainz 만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from app import album_registry as reg  # noqa: E402
from app.analysis.title_merge import add_rule, preview  # noqa: E402
from app.musicbrainz import MusicBrainz, norm  # noqa: E402
from normalize_titles import load_manual_title_merges  # noqa: E402


def hit(title, artist, year="2000"):
    return {"title": title, "artist": artist, "credits": [artist], "year": year}


class FakeMB:
    """artist 를 주면 by_artist, 없으면 by_title 을 돌려준다. errors 가 남아 있으면 그만큼 일시적 오류를 낸다."""

    def __init__(self, by_artist=None, by_title=None, errors=0, official=None):
        self.by_artist, self.by_title, self.errors = by_artist or {}, by_title or {}, errors
        self.official = official or {}          # {내 아티스트 표기: MusicBrainz 대표 이름}
        self.calls = []
        self.artist_calls = 0

    def artist_official_name(self, artist):
        self.artist_calls += 1
        return "ok", self.official.get(artist)

    def release_group_hits(self, album, artist=None, limit=25):
        self.calls.append((album, artist))
        if self.errors:
            self.errors -= 1
            return "error", []
        if not artist:
            return "ok", self.by_title.get(album, [])
        return "ok", [h for h in self.by_artist.get(album, []) if norm(h["artist"]) == norm(artist)]


class ClassifyTest(unittest.TestCase):
    def test_title_joined_by_a_slash_is_found_through_one_part(self):
        """MusicBrainz 검색이 "A/B" 통째로는 못 찾지만 "A / B" 로 등록돼 있고 한 부분(TORCH)으로는 찾아지는 경우."""
        class SlashMB(FakeMB):
            def release_group_hits(self, album, artist=None, limit=25):
                self.calls.append((album, artist))
                return "ok", [hit("時を刻む唄 / TORCH", "Lia", "2008")] if album == "TORCH" and artist else []

        mb = SlashMB()
        st, entry = reg.classify(mb, "Lia", "時を刻む唄/TORCH")
        self.assertEqual((st, entry["registered"]), ("ok", True))

    def test_registered_with_different_spelling_keeps_the_musicbrainz_title(self):
        mb = FakeMB(by_artist={"メグメル/だんご大家族": [hit("メグメル / だんご大家族", "eufonius")]})
        _, entry = reg.classify(mb, "eufonius", "メグメル/だんご大家族")
        self.assertEqual((entry["registered"], entry["mb_title"]), (True, "メグメル / だんご大家族"))
        mb = FakeMB(by_artist={"Same": [hit("Same", "eufonius")]})
        self.assertIsNone(reg.classify(mb, "eufonius", "Same")[1]["mb_title"])           # 글자까지 같으면 바꿀 게 없다

    def test_title_parts_only_for_titles_with_separators(self):
        self.assertEqual(reg._title_parts("時を刻む唄/TORCH"), ["TORCH", "時を刻む唄"])
        self.assertEqual(reg._title_parts("Plain Title"), [])
        self.assertEqual(reg._title_parts("Single"), [])

    def test_exact_title_is_registered_even_with_different_case_and_accents(self):
        mb = FakeMB(by_artist={"re": [hit("RE", "Café Tacvba")]})
        st, entry = reg.classify(mb, "cafe tacvba", "re")
        self.assertEqual((st, entry["registered"], entry["candidates"]), ("ok", True, []))
        self.assertEqual(len(mb.calls), 1)                       # 등록되어 있으면 두 번째 조회를 하지 않는다

    def test_longer_registered_title_becomes_candidate(self):
        mb = FakeMB(by_artist={"To Heart": [hit("To Heart Original Sound Track", "Leaf", "1997"), hit("Other", "Leaf")]})
        st, entry = reg.classify(mb, "Leaf", "To Heart")
        self.assertEqual(st, "ok")
        self.assertFalse(entry["registered"])
        self.assertEqual([c["title"] for c in entry["candidates"]], ["To Heart Original Sound Track"])
        self.assertTrue(entry["candidates"][0]["same_artist"])

    def test_shorter_registered_title_is_candidate_too(self):
        mb = FakeMB(by_artist={"Foo Bar Baz": [hit("Foo Bar", "Band")]})
        _, entry = reg.classify(mb, "Band", "Foo Bar Baz")
        self.assertEqual([c["title"] for c in entry["candidates"]], ["Foo Bar"])      # 꼬리표가 아닌 단어가 더 붙은 경우는 후보로만 보여 준다

    def test_unrelated_titles_are_not_candidates(self):
        mb = FakeMB(by_artist={"Moon": [hit("Sun", "Band")]})
        _, entry = reg.classify(mb, "Band", "Moon")
        self.assertEqual(entry, {"registered": False, "candidates": [], "mb_artist": None})

    def test_other_artist_candidates_only_when_none_for_the_artist(self):
        mb = FakeMB(by_title={"To Heart": [hit("To Heart Original Sound Track", "Various Artists"), hit("To Heart", "Someone")]})
        _, entry = reg.classify(mb, "Leaf", "To Heart")
        self.assertEqual([(c["title"], c["artist"], c["same_artist"]) for c in entry["candidates"]],
                         [("To Heart Original Sound Track", "Various Artists", False)])     # 제목이 같은 다른 아티스트의 것은 후보가 아니다
        self.assertEqual(len(mb.calls), 2)

    def test_same_artist_candidates_come_first_and_duplicates_collapse(self):
        mb = FakeMB(by_artist={"Hello": [hit("Hello Again", "Band"), hit("Hello Again", "Band", "2001"), hit("Hello There Long Name", "Band")]},
                    by_title={"Hello": [hit("Hello World", "Other")]})
        _, entry = reg.classify(mb, "Band", "Hello")
        self.assertEqual([c["title"] for c in entry["candidates"]], ["Hello Again", "Hello There Long Name"])

    def test_short_names_do_not_match_by_containment(self):
        mb = FakeMB(by_artist={"Go": [hit("Gone Girl", "Band")]}, by_title={"Go": [hit("Go Away", "Other")]})
        _, entry = reg.classify(mb, "Band", "Go")
        self.assertEqual(entry["candidates"], [])

    def test_korean_artist_name_resolves_through_musicbrainz_name(self):
        """앨범 제목은 같은데 내 기록의 아티스트가 한글이라 MusicBrainz 의 Beenzino 와 안 맞는 경우."""
        mb = FakeMB(by_artist={"Up All Night": [hit("Up All Night", "Beenzino")]}, official={"빈지노": "Beenzino"})
        st, entry = reg.classify(mb, "빈지노", "Up All Night")
        self.assertEqual((st, entry["registered"], entry["mb_artist"]), ("ok", True, "Beenzino"))

    def test_alias_file_name_is_used_before_asking_musicbrainz(self):
        mb = FakeMB(by_artist={"Up All Night": [hit("Up All Night", "Beenzino")]})
        _, entry = reg.classify(mb, "빈지노", "Up All Night", alias="Beenzino")
        self.assertEqual((entry["registered"], entry["mb_artist"]), (True, "Beenzino"))
        self.assertEqual(mb.artist_calls, 0)

    def test_korean_artist_and_renamed_album_gives_candidate_under_musicbrainz_name(self):
        mb = FakeMB(by_artist={"Up All": [hit("Up All Night (Deluxe)", "Beenzino")]}, official={"빈지노": "Beenzino"})
        _, entry = reg.classify(mb, "빈지노", "Up All")
        self.assertEqual((entry["registered"], entry["mb_artist"], [c["title"] for c in entry["candidates"]]), (False, "Beenzino", ["Up All Night (Deluxe)"]))
        self.assertTrue(entry["candidates"][0]["same_artist"])

    def test_credit_only_artist_name_found_by_title_search(self):
        """artist 로 좁힌 검색은 비고, 제목만으로 찾으면 크레딧에 내 아티스트 표기(Traffic Jammies)가 있는 경우. 대표 이름이 내 표기와 같으면 바꿀 이름은 없다."""
        h = {"title": "キチク", "artist": "トラフィックジャミーズ", "credits": ["トラフィックジャミーズ", "Traffic Jammies"], "canon": ["Traffic Jammies"], "year": "2003"}
        st, entry = reg.classify(FakeMB(by_title={"キチク": [h]}), "Traffic Jammies", "キチク")
        self.assertEqual((st, entry["registered"], entry["mb_artist"]), ("ok", True, None))

    def test_credit_name_is_not_the_canonical_name(self):
        """검정치마(대표 이름)의 앨범에 The Black Skirts 로 표기돼 있어도 검정치마 → The Black Skirts 로 바꾸라고 하면 안 된다."""
        h = {"title": "TEAM BABY", "artist": "The Black Skirts", "credits": ["The Black Skirts", "검정치마"], "canon": ["검정치마"], "year": "2017"}
        _, entry = reg.classify(FakeMB(by_title={"TEAM BABY": [h]}), "검정치마", "TEAM BABY")
        self.assertEqual((entry["registered"], entry["mb_artist"]), (True, None))

    def test_credit_only_name_suggests_the_canonical_name(self):
        h = {"title": "Album X", "artist": "Foo", "credits": ["Foo", "Bar"], "canon": ["Bar"], "year": "2001"}
        _, entry = reg.classify(FakeMB(by_title={"Album X": [h]}), "Foo", "Album X")
        self.assertEqual((entry["registered"], entry["mb_artist"]), (True, "Bar"))

    def test_loose_substring_artist_match_is_not_enough_without_the_artist_filter(self):
        """Kill Bill 이 Kill Bill: The Rapper 의 부분 문자열이라 다른 아티스트의 앨범이 맞는 것으로 잡히면 안 된다."""
        h = {"title": "Resin", "artist": "Kill Bill", "credits": ["Kill Bill"], "canon": ["Kill Bill"], "year": "2010"}
        _, entry = reg.classify(FakeMB(by_title={"Resin": [h]}), "Kill Bill: The Rapper", "Resin")
        self.assertEqual((entry["registered"], entry["mb_artist"]), (False, None))

    def test_same_title_by_unrelated_artist_is_still_not_registered(self):
        h = {"title": "キチク", "artist": "Someone Else", "credits": ["Someone Else"], "year": "2003"}
        _, entry = reg.classify(FakeMB(by_title={"キチク": [h]}), "Traffic Jammies", "キチク")
        self.assertEqual((entry["registered"], entry["candidates"]), (False, []))

    def test_old_entries_with_mb_artist_are_rechecked(self):
        base = {"artist": "A", "album": "One", "candidates": [], "registered": True}
        self.assertEqual(reg.state_of({**base, "v": 4, "mb_artist": None}), "registered")
        self.assertEqual(reg.state_of({**base, "v": 4, "mb_artist": "Foo"}), "unchecked")
        self.assertEqual(reg.state_of({**base, "v": reg.VERSION, "mb_artist": "Foo"}), "registered")

    def test_old_registered_entries_stay_valid_but_old_unregistered_are_rechecked(self):
        base = {"artist": "A", "album": "One", "candidates": []}
        self.assertEqual(reg.state_of({**base, "v": 2, "registered": True}), "registered")
        self.assertEqual(reg.state_of({**base, "v": 3, "registered": True}), "registered")
        self.assertEqual(reg.state_of({**base, "v": 3, "registered": False}), "unchecked")
        self.assertEqual(reg.state_of({**base, "v": 1, "registered": True}), "unchecked")

    def test_ep_and_single_suffix_is_stripped_automatically(self):
        mb = FakeMB(by_artist={"Foo": [hit("Foo", "Band")]})
        for album in ("Foo - EP", "Foo - Single", "Foo (Remastered 2011)"):
            _, entry = reg.classify(mb, "Band", album)
            self.assertTrue(entry["registered"], album)
            self.assertEqual(entry["candidates"], [])

    def test_stripped_title_is_not_searched_when_original_already_matches(self):
        mb = FakeMB(by_artist={"Foo - EP": [hit("Foo - EP", "Band")]})
        reg.classify(mb, "Band", "Foo - EP")
        self.assertEqual(len(mb.calls), 1)

    def test_artist_name_lookup_is_cached_per_run(self):
        mb = FakeMB(official={"빈지노": None})
        names = {}
        reg.classify(mb, "빈지노", "A1", names=names)
        reg.classify(mb, "빈지노", "A2", names=names)
        self.assertEqual(mb.artist_calls, 1)

    def test_transient_error_is_not_classified(self):
        st, entry = reg.classify(FakeMB(errors=1), "Band", "Album")
        self.assertEqual((st, entry), ("error", None))


class ArtistOfficialNameTest(unittest.TestCase):
    """MusicBrainz.artist_official_name: 이름·별칭이 딱 하나의 아티스트로 맞을 때만 대표 이름을 돌려준다."""

    def lookup(self, artists, artist="빈지노"):
        mb = ClientHitsTest().mb(ClientHitsTest.Resp(200, {"artists": artists}))
        return mb.artist_official_name(artist)

    def test_single_alias_match(self):
        self.assertEqual(self.lookup([{"name": "Beenzino", "score": 100, "aliases": [{"name": "빈지노"}]}]), ("ok", "Beenzino"))

    def test_same_name_or_ambiguous_or_low_score_is_none(self):
        self.assertEqual(self.lookup([{"name": "빈지노", "score": 100}]), ("ok", None))
        two = [{"name": "A", "score": 100, "aliases": [{"name": "빈지노"}]}, {"name": "B", "score": 95, "aliases": [{"name": "빈지노"}]}]
        self.assertEqual(self.lookup(two), ("ok", None))
        self.assertEqual(self.lookup([{"name": "Beenzino", "score": 60, "aliases": [{"name": "빈지노"}]}]), ("ok", None))


class ScanAndListTest(unittest.TestCase):
    PAIRS = [("A", "One", 30), ("B", "Two", 20), ("C", "Three", 10)]

    def mb(self):
        return FakeMB(by_artist={"One": [hit("One", "A")], "Two": [hit("Two Deluxe", "B")]})

    def test_scan_checks_most_played_first_and_skips_cached(self):
        cache = {}
        stats = reg.scan(self.PAIRS, cache, self.mb(), limit=2)
        self.assertEqual((stats["checked"], stats["registered"], stats["unregistered"], stats["remaining"]), (2, 1, 1, 1))
        self.assertEqual(reg.state_of(cache[reg.cache_key("A", "One")]), "registered")
        self.assertEqual(reg.state_of(cache[reg.cache_key("B", "Two")]), "unregistered")
        stats = reg.scan(self.PAIRS, cache, self.mb(), limit=5)
        self.assertEqual((stats["checked"], stats["remaining"]), (1, 0))      # 이미 확인한 둘은 다시 조회하지 않는다

    def test_scan_stops_after_repeated_transient_errors_and_caches_nothing_for_them(self):
        cache = {}
        stats = reg.scan(self.PAIRS * 2 + [("D", "Four", 1)], cache, FakeMB(errors=99), limit=10)
        self.assertTrue(stats["stopped_early"])
        self.assertEqual((stats["checked"], stats["errors"]), (0, 3))
        self.assertEqual(cache, {})

    def test_list_filters_counts_and_search(self):
        cache = {}
        reg.scan(self.PAIRS, cache, self.mb(), limit=2)
        out = reg.list_items(self.PAIRS, cache, "unregistered", "", 30, 0)
        self.assertEqual(out["counts"], {"unregistered": 1, "unchecked": 1, "ignored": 0, "registered": 1, "renamed_missing": 0})
        self.assertEqual([(i["album"], [c["title"] for c in i["candidates"]]) for i in out["items"]], [("Two", ["Two Deluxe"])])
        self.assertEqual(reg.list_items(self.PAIRS, cache, "all", "three", 30, 0)["total"], 1)
        self.assertEqual(reg.list_items(self.PAIRS, cache, "all", "", 1, 1)["items"][0]["album"], "Two")

    def test_ignore_and_recheck_keep_the_flag(self):
        cache = {}
        reg.scan(self.PAIRS, cache, self.mb(), limit=3)
        self.assertTrue(reg.set_ignored(cache, "B", "Two", True))
        self.assertFalse(reg.set_ignored(cache, "Z", "Nope", True))              # 확인하지 않은 앨범은 표시할 항목이 없다
        self.assertEqual([i["album"] for i in reg.list_items(self.PAIRS, cache, "unregistered", "", 30, 0)["items"]], ["Three"])   # 숨긴 Two 는 빠진다
        self.assertEqual(reg.list_items(self.PAIRS, cache, "ignored", "", 30, 0)["total"], 1)
        self.assertEqual(reg.check_one(cache, self.mb(), "B", "Two"), "ok")
        self.assertEqual(reg.state_of(cache[reg.cache_key("B", "Two")]), "ignored")

    def test_renamed_but_still_missing_gets_its_own_state(self):
        cache = {}
        reg.scan(self.PAIRS, cache, self.mb(), limit=3)                        # One 등록됨, Two·Three 등록 안 됨
        renamed = reg.renamed_map([{"kind": "album", "artist": "B", "variant": "Old Two", "canonical": "Two"},
                                   {"kind": "track", "artist": "C", "variant": "x", "canonical": "Three"}])       # 곡 규칙은 무시
        out = reg.list_items(self.PAIRS, cache, "renamed_missing", "", 30, 0, renamed)
        self.assertEqual([(i["album"], i["renamed_from"], i["state"]) for i in out["items"]], [("Two", "Old Two", "renamed_missing")])
        self.assertEqual((out["counts"]["renamed_missing"], out["counts"]["unregistered"]), (1, 1))
        self.assertEqual([i["album"] for i in reg.list_items(self.PAIRS, cache, "unregistered", "", 30, 0, renamed)["items"]], ["Three"])
        reg.set_ignored(cache, "B", "Two", True)                                # 그대로 두기가 우선
        self.assertEqual(reg.state_of(cache[reg.cache_key("B", "Two")], "Old Two"), "ignored")

    def test_old_version_entries_are_treated_as_unchecked(self):
        cache = {reg.cache_key("A", "One"): {"artist": "A", "album": "One", "registered": False, "candidates": []}}   # v 없음 = 옛 판정
        self.assertEqual(reg.state_of(cache[reg.cache_key("A", "One")]), "unchecked")
        stats = reg.scan(self.PAIRS, cache, self.mb(), limit=0)
        self.assertEqual((stats["checked"], stats["remaining"]), (3, 0))                 # limit 0 = 전부, 옛 항목도 다시 확인
        self.assertEqual(reg.state_of(cache[reg.cache_key("A", "One")]), "registered")

    def test_progress_called_every_save_interval(self):
        pairs = [(f"A{i}", f"Album{i}", 100 - i) for i in range(12)]
        seen = []
        reg.scan(pairs, {}, FakeMB(), 0, progress=seen.append)
        self.assertEqual(seen, [5, 10])

    def test_cache_round_trip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / reg.CACHE_NAME
            self.assertEqual(reg.load_cache(path), {})
            cache = {}
            reg.scan(self.PAIRS, cache, self.mb(), limit=3)
            reg.save_cache(path, cache)
            self.assertEqual(reg.load_cache(path), cache)
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(reg.load_cache(path), {})


class RenameToNewNameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rules = Path(self.tmp.name) / "title_merge.txt"
        self.df = pd.DataFrame([{"uts": str(i), "utc_time": f"t{i}", "artist": "Leaf", "album": "To Heart", "track": f"T{i}", "source": "L"} for i in range(3)])

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_name_needs_allow_new(self):
        new = "To Heart Original Sound Track"
        self.assertIn("없는", preview(self.df, "album", "Leaf", "To Heart", new, self.rules)["error"])
        self.assertIsNone(preview(self.df, "album", "Leaf", "To Heart", new, self.rules, allow_new=True)["error"])

    def test_variant_must_still_exist_and_names_must_differ(self):
        self.assertIn("없는", preview(self.df, "album", "Leaf", "Nope", "New", self.rules, allow_new=True)["error"])
        self.assertIn("서로 다른", preview(self.df, "album", "Leaf", "To Heart", "To Heart", self.rules, allow_new=True)["error"])

    def test_rule_written_for_new_name_loads_back(self):
        add_rule(self.rules, "album", "Leaf", "To Heart", "To Heart Original Sound Track")
        self.assertEqual(load_manual_title_merges(self.rules), {("album", "Leaf", "To Heart"): "To Heart Original Sound Track"})


class BulkPlanTest(unittest.TestCase):
    def entry(self, artist, album, registered, cands=(), mb_artist=None):
        return reg.cache_key(artist, album), {"v": reg.VERSION, "artist": artist, "album": album, "registered": registered,
                                               "candidates": list(cands), "mb_artist": mb_artist, "ignored": False}

    def cache(self, *items):
        return dict(items)

    def test_artist_with_single_musicbrainz_name_is_planned(self):
        cache = self.cache(self.entry("빈지노", "A", True, mb_artist="Beenzino"), self.entry("빈지노", "B", True, mb_artist="Beenzino"))
        plan = reg.bulk_plan(cache, {"빈지노": 120})
        self.assertEqual(plan["artists"], [{"artist": "빈지노", "to": "Beenzino", "albums": 2, "rows": 120, "joins": False, "linked": False}])
        self.assertEqual(plan["ambiguous"], [])

    def test_locked_artists_are_listed_as_mapped_and_not_planned(self):
        cache = self.cache(self.entry("실리카겔", "A", True, mb_artist="Silica Gel"), self.entry("빈지노", "B", True, mb_artist="Beenzino"))
        plan = reg.bulk_plan(cache, {"실리카겔": 30, "빈지노": 120}, locked={"실리카겔", "Silica Gel"})
        self.assertEqual([a["artist"] for a in plan["artists"]], ["빈지노"])
        self.assertEqual(plan["mapped"], [{"artist": "실리카겔", "to": "Silica Gel", "rows": 30}])

    def test_artist_sharing_a_credit_part_with_another_is_marked_linked(self):
        cache = self.cache(self.entry("LIA & VISUAL ARTS / Key", "A", True, mb_artist="Lia"), self.entry("Solo", "B", True, mb_artist="Soloist"))
        plan = reg.bulk_plan(cache, {"LIA & VISUAL ARTS / Key": 5, "VISUAL ARTS / Key": 9, "Solo": 3})
        self.assertEqual({a["artist"]: a["linked"] for a in plan["artists"]}, {"LIA & VISUAL ARTS / Key": True, "Solo": False})

    def test_two_musicbrainz_names_are_ambiguous_and_not_planned(self):
        cache = self.cache(self.entry("X", "A", True, mb_artist="Foo"), self.entry("X", "B", True, mb_artist="Bar"))
        plan = reg.bulk_plan(cache, {"X": 10})
        self.assertEqual((plan["artists"], plan["ambiguous"]), ([], [{"artist": "X", "options": ["Bar", "Foo"], "rows": 10}]))

    def test_contradicting_pair_is_not_planned(self):
        cache = self.cache(self.entry("검정치마", "A", True, mb_artist="The Black Skirts"), self.entry("The Black Skirts", "B", True, mb_artist="검정치마"))
        plan = reg.bulk_plan(cache, {"검정치마": 78, "The Black Skirts": 58})
        self.assertEqual(plan["artists"], [])
        self.assertEqual(sorted(x["artist"] for x in plan["ambiguous"]), ["The Black Skirts", "검정치마"])

    def test_existing_target_name_is_marked_as_join_and_missing_artists_are_skipped(self):
        cache = self.cache(self.entry("Hayashibara Megumi", "A", True, mb_artist="林原めぐみ"), self.entry("Gone", "B", True, mb_artist="Z"))
        plan = reg.bulk_plan(cache, {"Hayashibara Megumi": 5, "林原めぐみ": 50})
        self.assertEqual([(a["artist"], a["joins"]) for a in plan["artists"]], [("Hayashibara Megumi", True)])     # 기록에 없는 아티스트(Gone)는 뺀다

    def test_single_same_artist_candidate_is_planned_but_only_trivial_differences_are_safe(self):
        c = lambda t, same=True: {"title": t, "artist": "X", "year": "2000", "same_artist": same}
        cache = self.cache(
            self.entry("X", "Magnolia Electric Co.", False, [c("The Magnolia Electric Co.")]),
            self.entry("X", "prohibitions", False, [c("prohibitions ep")]),
            self.entry("X", "Blackstar", False, [c("Blackstar Radio Edits")]),
            self.entry("X", "Two", False, [c("Two A"), c("Two B")]),                 # 후보가 둘 이상이면 계획에 없다
            self.entry("X", "Other", False, [c("Other Thing", same=False)]),         # 아티스트가 다른 후보도 없다
        )
        plan = reg.bulk_plan(cache, {"X": 1})
        self.assertEqual([(a["album"], a["safe"]) for a in plan["albums"]],
                         [("Magnolia Electric Co.", True), ("prohibitions", True), ("Blackstar", False)])

    def test_ignored_and_old_entries_are_left_out(self):
        k, e = self.entry("X", "A", False, [{"title": "A B", "artist": "X", "year": None, "same_artist": True}])
        e["ignored"] = True
        old = {**e, "ignored": False, "v": 1}
        self.assertEqual(reg.bulk_plan({k: e}, {"X": 1})["albums"], [])
        self.assertEqual(reg.bulk_plan({k: old}, {"X": 1})["albums"], [])


class BatchRulesTest(unittest.TestCase):
    def test_add_rules_round_trip_and_restore(self):
        from app.analysis import artist_merge as am, title_merge as tm
        with tempfile.TemporaryDirectory() as tmp:
            ap, tp = Path(tmp) / "artist_merge.txt", Path(tmp) / "title_merge.txt"
            before = am.add_rules(ap, [("빈지노", "Beenzino"), ("뉴진스", "NewJeans")])
            self.assertIsNone(before)
            self.assertEqual(am.load_rules(ap), {"빈지노": "Beenzino", "뉴진스": "NewJeans"})
            tm.add_rules(tp, [("album", "Leaf", "To Heart", "To Heart Original Sound Track"), ("album", "Beenzino", "A", "B")])
            self.assertEqual(load_manual_title_merges(tp), {("album", "Leaf", "To Heart"): "To Heart Original Sound Track", ("album", "Beenzino", "A"): "B"})
            snapshot = tp.read_text(encoding="utf-8")
            before = tm.add_rules(tp, [("album", "Leaf", "x", "y")])
            self.assertEqual(before, snapshot)
            tm.restore_rules(tp, before)
            self.assertEqual(tp.read_text(encoding="utf-8"), snapshot)


class ClientHitsTest(unittest.TestCase):
    """MusicBrainz.release_group_hits 가 검색 결과를 그대로 모양만 바꿔 돌려주는지 (가짜 세션)."""

    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body = status, body

        def json(self):
            return self._body

    class Session:
        def __init__(self, resp):
            self.resp, self.params = resp, []

        def get(self, url, params=None, headers=None, timeout=None):
            self.params.append(params)
            return self.resp

    def mb(self, resp):
        return MusicBrainz(session=self.Session(resp), gap=0, sleep=lambda s: None)

    def test_hits_shape_and_query(self):
        body = {"release-groups": [{"title": "X Y", "first-release-date": "1997-10-24",
                                    "artist-credit": [{"name": "Leaf", "joinphrase": "", "artist": {"name": "Leaf"}}]}]}
        mb = self.mb(self.Resp(200, body))
        st, hits = mb.release_group_hits("X", "Leaf")
        self.assertEqual((st, hits[0]["title"], hits[0]["artist"], hits[0]["year"]), ("ok", "X Y", "Leaf", "1997"))
        self.assertIn('artist:"Leaf"', mb.session.params[0]["query"])
        self.assertIn('artistname:"Leaf"', mb.session.params[0]["query"])           # 표기(HYUKOH)와 대표 이름(혁오) 둘 다로 찾는다
        mb.release_group_hits("X")
        self.assertNotIn("artist:", mb.session.params[1]["query"])

    def test_bad_query_is_empty_not_error(self):
        self.assertEqual(self.mb(self.Resp(400, None)).release_group_hits("X", "Y"), ("ok", []))


if __name__ == "__main__":
    unittest.main()


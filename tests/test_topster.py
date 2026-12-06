"""탑스터 후보·저장 테스트 (합성 데이터만, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (처음 들은 날은 서울 기준이라 시간대를 고정한다)

from app.analysis import topster, topster_store  # noqa: E402


def frame(spec):
    """spec: [(artist, album, 재생 수, 첫 재생 날짜)] -> 기록 (재생은 첫 날부터 하루 1번씩)."""
    rows = []
    for artist, album, n, day in spec:
        for i in range(n):
            rows.append({"utc_time": f"2026-02-{day + i:02d} 03:00:00", "artist": artist, "album": album, "track": f"t{i % 3}", "source": "L"})
    return pd.DataFrame(rows)


class FakeYears:
    def __init__(self, table):
        self.table = table

    def get(self, artist, album):
        y = self.table.get((artist, album))
        return {"year": y, "src": "musicbrainz"} if y else None


def meta(years=None, album_tags=None, artist_tags=None, cover=None):
    return topster.Meta(years=FakeYears(years or {}), album_tags=lambda a, b: (album_tags or {}).get((a, b)),
                        artist_tags=lambda a: (artist_tags or {}).get(a, []), cover=cover or (lambda a, b: None))


def keys(result):
    return [i["key"] for i in result["items"]]


class OrderTest(unittest.TestCase):
    SPEC = [("Beta", "B2", 3, 5), ("Alpha", "A1", 3, 5), ("Gamma", "G1", 3, 2), ("Delta", "D1", 5, 9), ("Eps", "E1", 1, 1)]

    def test_plays_then_first_played_then_name(self):
        r = topster.candidates(frame(self.SPEC), "top", {}, 10, meta=meta())
        self.assertEqual([i["album"] for i in r["items"]], ["D1", "G1", "A1", "B2", "E1"])     # 5회 → (3회: 2월 2일 먼저) → (같은 날: 이름순) → 1회
        self.assertEqual(r["items"][1]["first_played"], "2026-02-02")

    def test_order_does_not_depend_on_row_order(self):
        df = frame(self.SPEC)
        want = keys(topster.candidates(df, "top", {}, 10, meta=meta()))
        for seed in range(5):
            shuffled = df.sample(frac=1, random_state=seed).reset_index(drop=True)
            self.assertEqual(keys(topster.candidates(shuffled, "top", {}, 10, meta=meta())), want)

    def test_same_album_with_credit_and_case_variants_is_one_item(self):
        df = frame([("Lia", "Air OST", 3, 1), ("VISUAL ARTS / Key", "Air OST", 2, 1), ("LIA & VISUAL ARTS / Key", "air ost", 2, 1)])
        r = topster.candidates(df, "top", {}, 10, meta=meta())
        self.assertEqual(len(r["items"]), 1)
        self.assertEqual(r["items"][0]["count"], 7)

    def test_same_title_from_different_artists_stays_separate(self):
        r = topster.candidates(frame([("A", "Untitled", 2, 1), ("B", "Untitled", 2, 1)]), "top", {}, 10, meta=meta())
        self.assertEqual(len(r["items"]), 2)

    def test_not_enough_albums_returns_fewer_without_padding(self):
        r = topster.candidates(frame(self.SPEC), "top", {}, 25, meta=meta())
        self.assertEqual((len(r["items"]), r["available"], r["total_albums"]), (5, 5, 5))

    def test_limit_and_min_plays(self):
        df = frame(self.SPEC)
        self.assertEqual(len(topster.candidates(df, "top", {}, 2, meta=meta())["items"]), 2)
        r = topster.candidates(df, "top", {}, 10, min_plays=3, meta=meta())
        self.assertEqual((len(r["items"]), r["available"]), (4, 4))
        self.assertEqual(len(topster.candidates(df, "top", {}, 10_000, meta=meta())["items"]), 5)      # 상한은 칸 최대치

    def test_empty_and_albumless_data(self):
        empty = pd.DataFrame(columns=["utc_time", "artist", "album", "track", "source"])
        for df in (empty, frame([("A", "", 3, 1)])):
            r = topster.candidates(df, "top", {}, 10, meta=meta())
            self.assertEqual((r["items"], r["available"], r["total_albums"]), ([], 0, 0))
        self.assertEqual(topster.presets_info(empty, meta())["genres"], [])

    def test_cover_comes_from_cache_lookup_only(self):
        r = topster.candidates(frame([("A", "X", 1, 1), ("B", "Y", 1, 2)]), "top", {}, 5,
                               meta=meta(cover=lambda a, b: f"/c/{a}-{b}" if a == "A" else None))
        self.assertEqual([i["cover_url"] for i in r["items"]], ["/c/A-X", None])

    def test_unknown_preset(self):
        with self.assertRaises(ValueError):
            topster.candidates(frame(self.SPEC), "nope", {}, 5, meta=meta())


class FakeDurations:
    """곡 길이 조회 대신 쓰는 가짜 (listening_time.durations). 이름 -> 초, 모르면 None."""

    def __init__(self, secs):
        self.secs = secs

    def get_many(self, pairs):
        return {(a, t): self.secs.get((a, t)) for a, t in pairs}


class TimeMetricTest(unittest.TestCase):
    # t0, t1, t2 가 번갈아 재생된다 (frame 참고). A1: 5회, 짧은 곡 / B1: 2회, 긴 곡 / C1: 3회, 길이 모름
    SPEC = [("Alpha", "A1", 5, 1), ("Beta", "B1", 2, 1), ("Gamma", "C1", 3, 1)]
    SECS = {("Alpha", "t0"): 60, ("Alpha", "t1"): 60, ("Alpha", "t2"): 60, ("Beta", "t0"): 600, ("Beta", "t1"): 600, ("Beta", "t2"): 600}

    def run_time(self, spec=None, **kw):
        from app.analysis import listening_time
        with mock.patch.object(listening_time, "durations", FakeDurations(self.SECS)):
            return topster.candidates(frame(spec or self.SPEC), "top", {}, 10, meta=meta(), metric="time", **kw)

    def test_longest_listened_first_and_unknown_length_last(self):
        r = self.run_time()
        self.assertEqual([i["album"] for i in r["items"]], ["B1", "A1", "C1"])      # 1200초 > 300초 > 0초(길이 모름)
        self.assertEqual([i["seconds"] for i in r["items"]], [1200, 300, 0])
        self.assertEqual(r["metric"], "time")

    def test_plays_metric_is_unchanged_and_has_no_seconds(self):
        r = topster.candidates(frame(self.SPEC), "top", {}, 10, meta=meta())
        self.assertEqual([i["album"] for i in r["items"]], ["A1", "C1", "B1"])
        self.assertNotIn("seconds", r["items"][0])
        self.assertIsNone(r["time_coverage"])

    def test_ties_fall_back_to_plays_then_first_played_then_name(self):
        r = self.run_time([("Gamma", "C1", 3, 5), ("Delta", "D1", 3, 2), ("Eps", "E1", 4, 9)])        # 길이를 전부 몰라서 시간은 모두 0
        self.assertEqual([i["album"] for i in r["items"]], ["E1", "D1", "C1"])

    def test_time_coverage_reports_known_length_share(self):
        cov = self.run_time()["time_coverage"]
        self.assertEqual((cov["known_plays"], cov["total_plays"]), (7, 10))
        self.assertTrue(cov["reliable"])                                        # 7/10 = 70% (기준 이상)

    def test_order_does_not_depend_on_row_order(self):
        from app.analysis import listening_time
        df = frame(self.SPEC)
        with mock.patch.object(listening_time, "durations", FakeDurations(self.SECS)):
            want = keys(topster.candidates(df, "top", {}, 10, meta=meta(), metric="time"))
            shuffled = df.sample(frac=1, random_state=3).reset_index(drop=True)
            self.assertEqual(keys(topster.candidates(shuffled, "top", {}, 10, meta=meta(), metric="time")), want)

    def test_empty_history_and_bad_metric(self):
        self.assertEqual(topster.candidates(pd.DataFrame(), "top", {}, 5, meta=meta(), metric="time")["items"], [])
        with self.assertRaises(ValueError):
            topster.candidates(frame(self.SPEC), "top", {}, 5, meta=meta(), metric="bogus")


class DecadeTest(unittest.TestCase):
    def test_filters_by_decade_and_reports_coverage(self):
        df = frame([("A", "Old", 4, 1), ("B", "Mid", 3, 1), ("C", "Unknown", 2, 1), ("D", "New", 1, 1)])
        m = meta(years={("A", "Old"): 1994, ("B", "Mid"): 1999, ("D", "New"): 2011})
        r = topster.candidates(df, "decade", {"decade": 1990}, 10, meta=m)
        self.assertEqual([i["album"] for i in r["items"]], ["Old", "Mid"])
        self.assertEqual(r["items"][0]["year"], 1994)
        cov = r["coverage"]
        self.assertEqual((cov["known_plays"], cov["total_plays"]), (8, 10))                # 연도를 모르는 앨범(2회)은 비율에서 모른 쪽
        self.assertTrue(cov["reliable"])

    def test_low_coverage_is_not_reliable(self):
        df = frame([("A", "Old", 1, 1), ("C", "Unknown", 5, 1)])
        r = topster.candidates(df, "decade", {"decade": 1990}, 10, meta=meta(years={("A", "Old"): 1990}))
        self.assertFalse(r["coverage"]["reliable"])

    def test_bad_decade(self):
        for bad in (None, "abc", 1995, 1800):
            with self.assertRaises(ValueError):
                topster.candidates(frame([("A", "Old", 1, 1)]), "decade", {"decade": bad}, 5, meta=meta())

    def test_presets_info_lists_decades_with_plays(self):
        df = frame([("A", "Old", 4, 1), ("B", "Mid", 3, 1), ("D", "New", 1, 1)])
        info = topster.presets_info(df, meta(years={("A", "Old"): 1994, ("B", "Mid"): 1999, ("D", "New"): 2011}))
        self.assertEqual([(d["decade"], d["albums"], d["plays"]) for d in info["decades"]], [(1990, 2, 7), (2010, 1, 1)])


class GenreTest(unittest.TestCase):
    DF = frame([("A", "Live", 5, 1), ("A", "Studio", 4, 1), ("B", "NoTags", 3, 1), ("C", "Other", 2, 1)])
    ALBUM_TAGS = {("A", "Live"): [{"name": "Rock", "count": 100}, {"name": "blues", "count": 40}, {"name": "jazz", "count": 10}],
                  ("A", "Studio"): []}                                                      # 확인했지만 앨범 태그 없음
    ARTIST_TAGS = {"A": [{"name": "jazz", "count": 100}, {"name": "rock", "count": 80}], "C": [{"name": "rock", "count": 50}]}

    def run_preset(self, genre):
        return topster.candidates(self.DF, "genre", {"genre": genre}, 10, meta=meta(album_tags=self.ALBUM_TAGS, artist_tags=self.ARTIST_TAGS))

    def test_album_tags_win_and_artist_tags_fill_in(self):
        r = self.run_preset("rock")
        self.assertEqual([(i["album"], i["genre_src"]) for i in r["items"]], [("Live", "album"), ("Studio", "artist"), ("Other", "artist")])

    def test_album_tag_decides_even_if_the_artist_differs(self):
        r = self.run_preset("jazz")
        self.assertEqual([i["album"] for i in r["items"]], ["Studio"])               # Live 는 앨범 태그에서 jazz(점수 10)가 기준 미만이라 제외

    def test_case_insensitive_genre_and_coverage(self):
        r = self.run_preset("ROCK")
        self.assertEqual(len(r["items"]), 3)
        cov = r["coverage"]
        self.assertEqual((cov["known_plays"], cov["total_plays"], cov["album_plays"]), (11, 14, 5))      # NoTags(3회)는 장르를 모른다

    def test_needs_a_genre(self):
        with self.assertRaises(ValueError):
            self.run_preset("")

    def test_genre_list_by_plays(self):
        info = topster.presets_info(self.DF, meta(album_tags=self.ALBUM_TAGS, artist_tags=self.ARTIST_TAGS))
        self.assertEqual(info["genres"][0]["name"], "rock")
        self.assertEqual([g["name"] for g in info["genres"]], ["rock", "blues", "jazz"])        # rock 11, blues 5, jazz 4


class MergeAwareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        rules = Path(self.tmp.name) / "rules"
        rules.mkdir()
        (rules / "artist_merge.txt").write_text("Old Name -> New Name\n", encoding="utf-8")
        self._env = mock.patch.dict(os.environ, {"AYM_RULES_DIR": str(rules)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def test_artist_preset_includes_merged_names(self):
        df = frame([("New Name", "Record", 3, 1), ("Other", "Else", 2, 1)])
        for name in ("New Name", "Old Name", "new name"):
            r = topster.candidates(df, "artist", {"artist": name}, 10, meta=meta())
            self.assertEqual([i["album"] for i in r["items"]], ["Record"], name)

    def test_artist_preset_needs_a_name(self):
        with self.assertRaises(ValueError):
            topster.candidates(frame([("A", "X", 1, 1)]), "artist", {}, 5, meta=meta())

    def test_saved_slot_follows_artist_merge(self):
        df = frame([("New Name", "Record", 3, 1)])
        res = topster.resolve_slots(df, [{"artist": "Old Name", "album": "Record"}], meta=meta())
        self.assertTrue(res[0]["found"])
        self.assertEqual((res[0]["artist"], res[0]["album"], res[0]["count"]), ("New Name", "Record", 3))


class ResolveTest(unittest.TestCase):
    DF = frame([("Pink Floyd", "The Wall", 4, 1), ("Lia", "Air OST", 3, 1), ("VISUAL ARTS / Key", "Air OST", 2, 1), ("Radiohead", "Kid A", 2, 1)])

    def test_found_empty_and_missing(self):
        res = topster.resolve_slots(self.DF, [{"artist": "pink floyd", "album": "the  wall!", "pinned": True}, None,
                                              {"artist": "Pink Floyd", "album": "Meddle"}, {"artist": "", "album": ""}], meta=meta())
        self.assertEqual((res[0]["found"], res[0]["album"], res[0]["count"], res[0]["pinned"]), (True, "The Wall", 4, True))
        self.assertEqual(res[1], {"empty": True})
        self.assertEqual((res[2]["found"], res[2]["album"], res[2]["artist"]), (False, "Meddle", "Pink Floyd"))   # 저장된 이름은 그대로
        self.assertEqual(res[3], {"empty": True})

    def test_credit_variants_resolve_to_one_album(self):
        res = topster.resolve_slots(self.DF, [{"artist": "VISUAL ARTS / Key", "album": "Air OST"}], meta=meta())
        self.assertEqual((res[0]["found"], res[0]["count"]), (True, 5))

    def test_wrong_artist_is_not_found(self):
        res = topster.resolve_slots(self.DF, [{"artist": "Radiohead", "album": "The Wall"}], meta=meta())
        self.assertFalse(res[0]["found"])

    def test_album_rename_rule_links_to_new_title(self):
        df = frame([("Aya", "To Heart Original Sound Track", 3, 1)])
        rules = [{"kind": "album", "artist": "Aya", "variant": "To Heart", "canonical": "To Heart Original Sound Track"}]
        slot = [{"artist": "Aya", "album": "To Heart"}]
        self.assertFalse(topster.resolve_slots(df, slot, meta=meta())[0]["found"])
        res = topster.resolve_slots(df, slot, rules, meta=meta())
        self.assertEqual((res[0]["found"], res[0]["album"]), (True, "To Heart Original Sound Track"))

    def test_empty_history(self):
        empty = pd.DataFrame(columns=["utc_time", "artist", "album", "track", "source"])
        self.assertFalse(topster.resolve_slots(empty, [{"artist": "A", "album": "B"}], meta=meta())[0]["found"])

    def test_year_and_cover_are_attached(self):
        res = topster.resolve_slots(self.DF, [{"artist": "Radiohead", "album": "Kid A"}],
                                    meta=meta(years={("Radiohead", "Kid A"): 2000}, cover=lambda a, b: "/c/kida"))
        self.assertEqual((res[0]["year"], res[0]["cover_url"]), (2000, "/c/kida"))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "topsters.json"

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, **kw):
        base = {"name": "내 최애", "cols": 2, "rows": 2, "slots": [{"artist": "A", "album": "X", "pinned": True}, None, {"artist": "B", "album": "Y"}]}
        base.update(kw)
        return base

    def test_round_trip_and_slot_padding(self):
        saved = topster_store.upsert(self.path, self.item(preset={"id": "top", "params": {"start": "2026-01-01", "end": None}}))
        self.assertEqual(len(saved["slots"]), 4)
        self.assertEqual(saved["slots"][0], {"artist": "A", "album": "X", "pinned": True})
        self.assertEqual(saved["slots"][3], None)
        self.assertEqual(topster_store.load(self.path), [saved])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 1)

    def test_update_keeps_id_and_created_and_resizes_slots(self):
        first = topster_store.upsert(self.path, self.item())
        again = topster_store.upsert(self.path, self.item(id=first["id"], name="바꾼 이름", cols=1, rows=1))
        self.assertEqual((again["id"], again["created"], again["name"], len(again["slots"])), (first["id"], first["created"], "바꾼 이름", 1))
        self.assertEqual(len(topster_store.load(self.path)), 1)

    def test_no_id_makes_a_copy(self):
        a = topster_store.upsert(self.path, self.item())
        b = topster_store.upsert(self.path, self.item())
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(len(topster_store.load(self.path)), 2)

    def test_invalid_input_writes_nothing(self):
        for bad in (self.item(name="  "), self.item(name="가" * 61), self.item(cols=0), self.item(rows=11), self.item(cols="x"), "nope"):
            with self.assertRaises(ValueError):
                topster_store.upsert(self.path, bad)
        self.assertFalse(self.path.exists())

    def test_options_are_cleaned(self):
        saved = topster_store.upsert(self.path, self.item(options={"names": True, "bg": "pink", "cell": 999, "gap": "none", "evil": 1, "title": " 제목 "}))
        o = saved["options"]
        self.assertEqual((o["names"], o["bg"], o["cell"], o["gap"], o["title"]), (True, "black", 300, 0.0, "제목"))     # 옛 문자열 간격은 숫자로 바뀐다
        self.assertNotIn("evil", o)

    def test_gap_and_font_are_numbers_within_range(self):
        clean = topster_store.clean_options
        self.assertEqual((clean({"gap": 3.456, "font": 120})["gap"], clean({"gap": 3.456, "font": 120})["font"]), (3.5, 120))
        self.assertEqual((clean({"gap": 99, "font": 5})["gap"], clean({"gap": 99, "font": 5})["font"]), (10.0, 50))      # 범위로 자른다
        self.assertEqual((clean({"gap": "normal"})["gap"], clean({})["gap"], clean({})["font"]), (2.6, 1.3, 100))
        for bad in (True, "x", None, float("nan")):
            self.assertEqual((clean({"gap": bad})["gap"], clean({"font": bad})["font"]), (1.3, 100))

    def test_max_saved(self):
        with mock.patch.object(topster_store, "MAX_SAVED", 2):
            topster_store.upsert(self.path, self.item())
            topster_store.upsert(self.path, self.item())
            with self.assertRaises(ValueError):
                topster_store.upsert(self.path, self.item())

    def test_delete(self):
        a = topster_store.upsert(self.path, self.item())
        self.assertFalse(topster_store.delete(self.path, "missing"))
        self.assertTrue(topster_store.delete(self.path, a["id"]))
        self.assertEqual(topster_store.load(self.path), [])

    def test_broken_file_is_kept_before_overwrite(self):
        self.path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(topster_store.load(self.path), [])
        topster_store.upsert(self.path, self.item())
        self.assertEqual((Path(self.tmp.name) / "topsters.json.broken").read_text(encoding="utf-8"), "{ not json")
        self.assertEqual(len(topster_store.load(self.path)), 1)

    def test_no_temp_files_left(self):
        topster_store.upsert(self.path, self.item())
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["topsters.json"])

    def test_saved_slots_survive_a_title_merge(self):
        """저장은 이름만 담으므로, 기록의 앨범 이름이 병합 규칙으로 바뀌어도 새 이름으로 다시 찾는다."""
        saved = topster_store.upsert(self.path, self.item(slots=[{"artist": "Aya", "album": "To Heart"}], cols=1, rows=1))
        df = frame([("Aya", "To Heart Original Sound Track", 3, 1)])
        rules = [{"kind": "album", "artist": "Aya", "variant": "To Heart", "canonical": "To Heart Original Sound Track"}]
        res = topster.resolve_slots(df, saved["slots"], rules, meta=meta())
        self.assertTrue(res[0]["found"])
        self.assertEqual(saved["slots"][0]["album"], "To Heart")                 # 저장 파일은 그대로


class EndpointTest(unittest.TestCase):
    def setUp(self):
        from app import main
        self.main = main
        self.tmp = tempfile.TemporaryDirectory()
        self._p = mock.patch.object(main, "TOPSTER_PATH", Path(self.tmp.name) / "topsters.json")
        self._p.start()

    def tearDown(self):
        self._p.stop()
        self.tmp.cleanup()

    def test_save_list_delete(self):
        r = self.main.topster_saved_set(self.main.TopsterSaveBody(item={"name": "t", "cols": 3, "rows": 3}))
        self.assertTrue(r["ok"])
        self.assertEqual(len(self.main.topster_saved_list()["items"]), 1)
        self.assertTrue(self.main.topster_saved_delete(r["item"]["id"])["removed"])
        self.assertEqual(self.main.topster_saved_list()["items"], [])

    def test_invalid_save_returns_error(self):
        self.assertIn("error", self.main.topster_saved_set(self.main.TopsterSaveBody(item={"name": "", "cols": 3, "rows": 3})))

    def test_candidates_errors_are_returned_not_raised(self):
        with mock.patch.object(self.main, "get_filtered_df", return_value=frame([("A", "X", 1, 1)])):
            self.assertIn("error", self.main.topster_candidates(preset="genre"))
            self.assertIn("error", self.main.topster_candidates(preset="nope"))
            self.assertIn("error", self.main.topster_candidates(metric="bogus"))
            self.assertEqual(self.main.topster_candidates()["available"], 1)

    def test_resolve_endpoint(self):
        with mock.patch.object(self.main, "get_filtered_df", return_value=frame([("A", "X", 2, 1)])):
            r = self.main.topster_resolve(self.main.TopsterResolveBody(slots=[{"artist": "A", "album": "X"}, None]))
        self.assertEqual([s.get("found") for s in r["slots"]], [True, None])


if __name__ == "__main__":
    unittest.main()

"""곡 길이 조회 규칙 테스트 (가짜 Last.fm 객체 사용, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.lastfm import durations as d  # noqa: E402


class FakeLastFm:
    """info: {(artist, track): 초}, search_results: [(artist, track)], errors: getInfo 가 일시적 오류를 낼 (artist, track) 집합."""

    def __init__(self, info=None, search_results=(), errors=()):
        self.info, self.search_results, self.errors = info or {}, list(search_results), set(errors)
        self.calls = []

    def get_duration(self, artist, track):
        self.calls.append(("info", artist, track))
        if (artist, track) in self.errors:
            return "error", 0
        return "ok", self.info.get((artist, track), 0)

    def search(self, artist, track):
        self.calls.append(("search", artist, track))
        return "ok", self.search_results


def apple(*tracks):
    return d.AppleDurations([{"Title": t, "Artist": a, "Track Duration": ms} for a, t, ms in tracks])


class TitleVariantsTest(unittest.TestCase):
    def test_strips_length_neutral_tags_only(self):
        self.assertEqual(d.title_variants("Come Together (2019 Mix)"), ["Come Together (2019 Mix)"])      # Mix 는 길이가 달라질 수 있어 유지
        self.assertEqual(d.title_variants("Money (2011 Remaster)"), ["Money (2011 Remaster)", "Money"])
        self.assertEqual(d.title_variants("Money - Remastered 2011"), ["Money - Remastered 2011", "Money"])
        self.assertEqual(d.title_variants("Song [Mono] (feat. X)"), ["Song [Mono] (feat. X)", "Song"])

    def test_live_remix_and_edit_are_kept(self):
        for t in ("Song (Live)", "Song (Remix)", "Song (Radio Edit)", "Song - Live at Budokan"):
            self.assertEqual(d.title_variants(t), [t])

    def test_title_without_tags_has_one_variant(self):
        self.assertEqual(d.title_variants("Plain Title"), ["Plain Title"])


class ResolveTest(unittest.TestCase):
    def test_apple_exact_match_is_used_first_without_network(self):
        fm = FakeLastFm()
        r = d.resolve_duration("Pink Floyd", "Money", fm, apple(("pink floyd", "MONEY", 382000)))
        self.assertEqual(r, {"sec": 382, "src": "apple"})
        self.assertEqual(fm.calls, [])

    def test_lastfm_exact_then_variant_then_search_then_apple_title(self):
        fm = FakeLastFm(info={("A", "Song"): 200})
        self.assertEqual(d.resolve_duration("A", "Song (2011 Remaster)", fm), {"sec": 200, "src": "lastfm:variant"})
        fm = FakeLastFm(info={("A", "Song"): 200})
        self.assertEqual(d.resolve_duration("A", "Song", fm), {"sec": 200, "src": "lastfm"})
        fm = FakeLastFm(info={("Artist Full", "Song"): 180}, search_results=[("Artist Full", "Song")])
        self.assertEqual(d.resolve_duration("Artist", "Song", fm), {"sec": 180, "src": "lastfm:search"})
        fm = FakeLastFm()
        self.assertEqual(d.resolve_duration("뉴진스", "Super Shy", fm, apple(("NewJeans", "Super Shy", 155000))), {"sec": 155, "src": "apple:title"})

    def test_search_hit_with_other_title_or_unrelated_artist_is_rejected(self):
        fm = FakeLastFm(info={("Other", "Song"): 100, ("A", "Song 2"): 100}, search_results=[("Other", "Song"), ("A", "Song 2")])
        self.assertEqual(d.resolve_duration("A", "Song", fm), {"sec": None, "src": None})

    def test_title_only_apple_match_requires_a_single_duration(self):
        ap = apple(("X", "Intro", 30000), ("Y", "Intro", 95000))
        self.assertIsNone(ap.get_title("Z", "Intro"))
        self.assertEqual(apple(("X", "Intro", 30000), ("Y", "Intro", 31000)).get_title("Z", "Intro"), 30)

    def test_transient_error_without_result_is_not_cacheable(self):
        fm = FakeLastFm(errors={("A", "Song")})
        self.assertIsNone(d.resolve_duration("A", "Song", fm))

    def test_transient_error_but_found_elsewhere_is_returned(self):
        fm = FakeLastFm(errors={("A", "Song")})
        self.assertEqual(d.resolve_duration("A", "Song", fm, apple(("A", "Song", 100000)))["sec"], 100)

    def test_not_found_is_a_cacheable_unknown(self):
        self.assertEqual(d.resolve_duration("A", "Song", FakeLastFm()), {"sec": None, "src": None})

    def test_search_can_be_disabled(self):
        fm = FakeLastFm(search_results=[("A", "Song")])
        d.resolve_duration("A", "Song", fm, use_search=False)
        self.assertNotIn("search", [c[0] for c in fm.calls])


class CacheAndLookupTest(unittest.TestCase):
    def test_needs_lookup_rules(self):
        self.assertTrue(d.needs_lookup(None))
        self.assertFalse(d.needs_lookup({"sec": 200, "tried": 0}))
        self.assertFalse(d.needs_lookup({"sec": None, "tried": 1000, "mb": True}, now=1000 + 86400))
        self.assertTrue(d.needs_lookup({"sec": None, "tried": 1000, "mb": True}, now=1000 + 31 * 86400))
        # Last.fm 만 보고 "없음"이라 한 곡(2026-12 Pro 오류로 잘못 저장된 것 포함)은 MusicBrainz 로 한 번 더
        self.assertTrue(d.needs_lookup({"sec": None, "tried": 1000}, now=1000 + 86400))

    def test_cache_roundtrip_and_lookup_with_spelling_tolerance(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / d.CACHE_NAME
            self.assertEqual(d.load_cache(p), {})
            d.save_cache(p, {d.cache_key("Pink Floyd", "Money"): {"sec": 382, "src": "apple", "tried": 1},
                             d.cache_key("X", "Unknown"): {"sec": None, "src": None, "tried": 1}})
            lk = d.DurationLookup(p)
            self.assertEqual(lk.get("pink  floyd", "MONEY"), 382)
            self.assertIsNone(lk.get("X", "Unknown"))
            self.assertEqual(lk.get("Floyd Tribute", "Money"), 382)          # 아티스트 표기가 달라도 곡명 길이가 하나뿐이면 사용
            self.assertIsNone(d.DurationLookup(Path(tmp) / "missing.json").get("A", "B"))

    def test_duration_carries_over_to_a_merged_artist_name(self):
        """병합으로 아티스트 이름이 바뀌어도 옛 이름으로 저장된 곡 길이를 쓴다 (같은 곡명에 다른 길이가 둘 이상이라 곡명만으로는 못 고르는 경우)."""
        import os
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / d.CACHE_NAME
            d.save_cache(p, {d.cache_key("LIA & V / K", "Song"): {"sec": 368, "src": "apple", "tried": 1},
                             d.cache_key("Other", "Song"): {"sec": 300, "src": "apple", "tried": 1}})
            rules_dir = Path(tmp) / "rules"
            rules_dir.mkdir()
            old = os.environ.get("AYM_RULES_DIR")
            os.environ["AYM_RULES_DIR"] = str(rules_dir)
            try:
                lk = d.DurationLookup(p)
                self.assertIsNone(lk.get("Lia", "Song"))                     # 병합 규칙이 없으면 곡명만으로는 고를 수 없다
                (rules_dir / "artist_merge.txt").write_text("LIA & V / K -> Lia\n", encoding="utf-8")
                self.assertEqual(lk.get("Lia", "Song"), 368)
            finally:
                if old is None:
                    os.environ.pop("AYM_RULES_DIR", None)
                else:
                    os.environ["AYM_RULES_DIR"] = old

    def test_load_apple_durations_from_zip_json_and_missing(self):
        tracks = [{"Title": "Money", "Artist": "Pink Floyd", "Track Duration": 382000}]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(d.load_apple_durations(tmp))
            self.assertIsNone(d.load_apple_durations(None))
            with zipfile.ZipFile(Path(tmp) / "Apple Music Library Tracks.json.zip", "w") as z:
                z.writestr("Apple Music Library Tracks.json", json.dumps(tracks))
            self.assertEqual(d.load_apple_durations(tmp).get_pair("pink floyd", "money"), 382)


SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fill_durations.py"


class FakeMB:
    def __init__(self, lengths=None, error=False):
        self.lengths, self.error, self.calls = lengths or {}, error, []

    def recording_length(self, artist, title):
        self.calls.append(title)
        if self.error:
            return "error", None
        return "ok", self.lengths.get(title)


class UnavailableLastFm:
    """Pro 필요 오류를 돌려주는 Last.fm (첫 호출 뒤로 disabled)."""
    def __init__(self):
        self.disabled, self.calls = False, 0

    def get_duration(self, artist, track):
        self.calls += 1
        self.disabled = True
        return "unavailable", 0

    def search(self, artist, track):
        raise AssertionError("disabled 이면 검색하지 않는다")


class MusicBrainzStepTest(unittest.TestCase):
    def test_musicbrainz_after_lastfm_is_unavailable(self):
        fm = UnavailableLastFm()
        res = d.resolve_duration("A", "Song", fm, None, mb=FakeMB({"Song": 201}))
        self.assertEqual(res, {"sec": 201, "src": "musicbrainz", "mb": True})
        self.assertEqual(fm.calls, 1)                                    # 거절당한 뒤로는 부르지 않는다

    def test_no_lastfm_key_uses_musicbrainz_with_title_variants(self):
        mb = FakeMB({"Song": 199})
        res = d.resolve_duration("A", "Song (2011 Remaster)", None, None, mb=mb)
        self.assertEqual(res["sec"], 199)
        self.assertEqual(mb.calls, ["Song (2011 Remaster)", "Song"])

    def test_not_found_anywhere_is_marked_as_checked_by_musicbrainz(self):
        self.assertEqual(d.resolve_duration("A", "Nope", None, None, mb=FakeMB()), {"sec": None, "src": None, "mb": True})

    def test_musicbrainz_error_is_not_cacheable(self):
        self.assertIsNone(d.resolve_duration("A", "Song", None, None, mb=FakeMB(error=True)))

    def test_lastfm_client_maps_pro_error_to_unavailable_and_stops(self):
        client = d.LastFmClient("key", gap=0)
        with mock.patch.object(d.requests, "get") as get:
            get.return_value.json.return_value = {"error": 33, "message": "Pro Required"}
            self.assertEqual(client.get_duration("A", "B"), ("unavailable", 0))
            self.assertTrue(client.disabled)
            self.assertEqual(client.get_duration("A", "C"), ("unavailable", 0))
            self.assertEqual(get.call_count, 1)


class FillScriptCliTest(unittest.TestCase):
    """최신 스크롭 불러오기 버튼이 부르는 형태(--json --limit)를 임시 data 폴더로 확인한다 (네트워크 없음)."""

    def run_cli(self, tmp, *flags):
        env = {k: v for k, v in __import__("os").environ.items() if k != "LASTFM_API_KEY"}
        return subprocess.run([sys.executable, str(SCRIPT), "--data-dir", tmp, *flags], capture_output=True, text=True, timeout=60, env={**env, "HOME": tmp})

    def write_csv(self, tmp, rows):
        header = "uts,utc_time,artist,album,track,source\n"
        (Path(tmp) / "u_scrobbles.csv").write_text(header + "".join(f"{i},2026-01-01 00:00:0{i},{a},{al},{t},L\n" for i, (a, al, t) in enumerate(rows, 1)), encoding="utf-8")

    def test_nothing_to_do_needs_no_api_key_and_reports_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_csv(tmp, [("A", "Al", "Song")])
            d.save_cache(Path(tmp) / d.CACHE_NAME, {d.cache_key("A", "Song"): {"sec": 200, "src": "lastfm", "tried": 1}})
            out = self.run_cli(tmp, "--json", "--limit", "60")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), {"found": 0, "unknown": 0, "skipped": 0, "remaining": 0})

    def test_dry_run_json_does_not_touch_the_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_csv(tmp, [("A", "Al", "Song")])
            out = self.run_cli(tmp, "--dry-run", "--json")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse((Path(tmp) / d.CACHE_NAME).exists())

    def test_track_pairs_are_ordered_by_plays(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fill_durations", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(SCRIPT.parent))
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            self.write_csv(tmp, [("A", "Al", "Old"), ("A", "Al", "Old"), ("A", "Al", "Old"), ("A", "Al", "New")])
            pairs = mod.track_pairs(Path(tmp) / "u_scrobbles.csv")
        self.assertEqual([t for _, t, _ in pairs], ["Old", "New"])           # 재생 많은 순


if __name__ == "__main__":
    unittest.main()

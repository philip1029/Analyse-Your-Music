"""ListenBrainz 매핑(mbid_mapping)으로 곡 길이·앨범 커버·장르 태그를 채우는 경로 테스트. 네트워크 없음.
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app import album_tags, listenbrainz_meta as lbm  # noqa: E402
from app.lastfm import album_art, client  # noqa: E402
from app.lastfm import durations as dur  # noqa: E402

import fetch_listenbrainz as fl  # noqa: E402
import fill_from_listenbrainz as ffl  # noqa: E402

REC, REC2 = "rec-1", "rec-2"
ART, ART2 = "art-1", "art-2"
RG, RG_COMP = "rg-album", "rg-compilation"


def listen(artist, track, album="", rec=REC, credits=None, rec_name=None, rg=RG, ts=1_790_000_000):
    md = {"artist_name": artist, "track_name": track, "release_name": album}
    if rec:
        md["mbid_mapping"] = {
            "recording_mbid": rec,
            "recording_name": rec_name if rec_name is not None else track,
            "artists": credits if credits is not None else [{"artist_credit_name": artist, "artist_mbid": ART, "join_phrase": ""}],
            "release_group_mbid": rg,
        }
    return {"listened_at": ts, "recording_msid": f"m{ts}", "track_metadata": md}


class CollectTest(unittest.TestCase):
    def test_keeps_only_mappings_whose_names_match(self):
        c = lbm.collect([
            listen("Pink Floyd", "Time", "The Dark Side of the Moon"),
            listen("Pink Floyd", "Money", rec_name="Money (live)"),                      # 매핑이 다른 곡(라이브)
            listen("Pink Floyd", "Echoes", credits=[{"artist_credit_name": "Pink Flamingos", "artist_mbid": ART2}]),  # 다른 아티스트
            listen("Pink Floyd", "Us and Them", rec=None),                              # 매핑 없음
        ])
        self.assertEqual((c.mapped, c.rejected, c.unmapped), (1, 2, 1))
        self.assertEqual(dict(c.recordings[dur.cache_key("Pink Floyd", "Time")]), {REC: 1})
        self.assertEqual(dict(c.artists["Pink Floyd"]), {ART: 1})
        self.assertEqual(dict(c.albums[("Pink Floyd", "The Dark Side of the Moon")]), {RG: 1})

    def test_remaster_suffix_and_width_differences_still_match(self):
        c = lbm.collect([listen("ハッピーエンダー", "ドリーミィ（隣人）", rec_name="ドリーミィ(隣人)"),
                         listen("Farben", "Live At Sonar - Remastered 2022", rec_name="Live at Sonar")])
        self.assertEqual(c.mapped, 2)

    def test_artist_mbid_only_from_an_exactly_matching_credit(self):
        credits = [{"artist_credit_name": "Ryoji Ikeda", "artist_mbid": ART, "join_phrase": " & "},
                   {"artist_credit_name": "Carsten Nicolai", "artist_mbid": ART2, "join_phrase": ""}]
        c = lbm.collect([listen("Ryoji Ikeda & Carsten Nicolai", "cyclo.", credits=credits),
                         listen("Ryoji Ikeda", "data.matrix", credits=credits[:1])])
        self.assertEqual(c.mapped, 2)
        self.assertNotIn("Ryoji Ikeda & Carsten Nicolai", c.artists)          # 공동 크레딧 이름에는 MBID 하나를 주지 않는다
        self.assertEqual(dict(c.artists["Ryoji Ikeda"]), {ART: 1})

    def test_winner_needs_a_clear_majority(self):
        from collections import Counter
        self.assertEqual(lbm._winner(Counter({"a": 3, "b": 1})), "a")
        self.assertIsNone(lbm._winner(Counter({"a": 2, "b": 2})))
        self.assertIsNone(lbm._winner(Counter()))


class FillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "albums").mkdir()
        (base / "artists").mkdir()
        for target, value in ((album_art, base / "albums"), (client, base / "artists")):
            p = mock.patch.object(target, "CACHE_DIR", value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(album_tags, "CACHE_PATH", base / "album_tags.json")      # 앨범 태그 캐시도 진짜 backend/cache 를 건드리지 않게
        p.start()
        self.addCleanup(p.stop)
        self.data = base
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, responses):
        def _req(method, url, payload):
            self.calls.append((method, url.rsplit("/1/", 1)[-1], payload))
            return responses[url.rsplit("/1/", 1)[-1]]
        return _req

    def test_durations_fill_only_unknown_tracks_in_batches(self):
        dur.save_cache(self.data / dur.CACHE_NAME, {dur.cache_key("A", "Known"): {"sec": 111, "src": "apple"}})
        c = lbm.collect([listen("A", "Known", rec=REC), listen("A", "New", rec=REC2), listen("A", "Silent", rec="rec-3")])
        req = self.request({"metadata/recording/": {REC2: {"recording": {"length": 291690}}, "rec-3": {"recording": {"length": None}}}})
        self.assertEqual(lbm.fill_durations(self.data, c, req, now=5), 1)
        cache = dur.load_cache(self.data / dur.CACHE_NAME)
        self.assertEqual(cache[dur.cache_key("A", "Known")]["sec"], 111)                  # 이미 아는 값은 그대로
        self.assertEqual(cache[dur.cache_key("A", "New")], {"sec": 292, "src": "listenbrainz-mb", "tried": 5, "mb": True})
        self.assertNotIn(dur.cache_key("A", "Silent"), cache)                             # 길이가 없으면 다른 경로에 맡긴다
        self.assertEqual(self.calls, [("POST", "metadata/recording/", {"recording_mbids": [REC2, "rec-3"]})])

    def test_cover_uses_the_release_group_whose_name_matches_the_album(self):
        c = lbm.collect([listen("A", "t1", "Blue (Remastered 2020)", rg=RG_COMP, ts=1), listen("A", "t1", "Blue (Remastered 2020)", rg=RG_COMP, ts=2),
                         listen("A", "t2", "Blue (Remastered 2020)", rg=RG, ts=3)])
        req = self.request({"metadata/release_group/": {
            RG_COMP: {"release_group": {"name": "Greatest Hits", "caa_id": 9, "caa_release_mbid": "rel-comp"}},
            RG: {"release_group": {"name": "Blue", "caa_id": 42, "caa_release_mbid": "rel-blue"}}}})
        self.assertEqual(lbm.fill_covers(c, req), 1)
        entry = json.loads(album_art._cache_path("A", "Blue (Remastered 2020)").read_text(encoding="utf-8"))
        self.assertEqual(entry["url"], "https://coverartarchive.org/release/rel-blue/42-500.jpg")
        self.assertEqual(entry["src"], "listenbrainz")

    def test_cover_skips_albums_that_already_have_one_and_names_that_do_not_match(self):
        album_art._save(album_art._cache_path("A", "Have"), "A", "Have", "https://x/1.jpg", "lastfm")
        c = lbm.collect([listen("A", "t", "Have"), listen("A", "u", "Other", rg=RG_COMP)])
        req = self.request({"metadata/release_group/": {RG_COMP: {"release_group": {"name": "Different", "caa_id": 1, "caa_release_mbid": "r"}}}})
        self.assertEqual(lbm.fill_covers(c, req), 0)
        self.assertEqual(self.calls[0][2], {"release_group_mbids": RG_COMP})              # 커버가 있는 앨범은 묻지도 않는다
        self.assertIsNone(album_art.cached_state("A", "Other"))                          # "없음"으로 저장하지 않는다

    def test_tags_prefer_genres_and_skip_cached_artists(self):
        client._write_cache(client._cache_path("Cached"), [{"name": "rock", "count": 100}])
        credits_b = [{"artist_credit_name": "Band", "artist_mbid": ART2, "join_phrase": ""}]
        c = lbm.collect([listen("Cached", "x"), listen("Band", "y", credits=credits_b)])
        req = self.request({"metadata/artist/": [{"artist_mbid": ART2, "tag": {"artist": [
            {"tag": "progressive rock", "count": 60, "genre_mbid": "g1"}, {"tag": "seen live", "count": 90},
            {"tag": "art rock", "count": 30, "genre_mbid": "g2"}]}}]})
        self.assertEqual(lbm.fill_tags(c, req), 1)
        self.assertEqual(json.loads(client._cache_path("Band").read_text(encoding="utf-8")),
                         [{"name": "progressive rock", "count": 100}, {"name": "art rock", "count": 50}])
        self.assertEqual(self.calls, [("GET", "metadata/artist/", {"artist_mbids": ART2, "inc": "tag"})])
        self.assertFalse(client.needs_fetch("Band"))

    def test_tags_fall_back_to_plain_tags_and_skip_missing_artists(self):
        c = lbm.collect([listen("Solo", "x", credits=[{"artist_credit_name": "Solo", "artist_mbid": ART}]),
                         listen("Ghost", "y", credits=[{"artist_credit_name": "Ghost", "artist_mbid": ART2}])])
        req = self.request({"metadata/artist/": [{"artist_mbid": ART, "tag": {"artist": [{"tag": "Ambient", "count": 3}]}}]})
        self.assertEqual(lbm.fill_tags(c, req), 1)
        self.assertEqual(json.loads(client._cache_path("Solo").read_text(encoding="utf-8")), [{"name": "ambient", "count": 100}])
        self.assertTrue(client.needs_fetch("Ghost"))                                     # 응답에 없으면 MusicBrainz 검색에 맡긴다


class Resp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self.data, self.headers = status, data, headers or {}

    def json(self):
        return self.data


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        for name in ("albums", "artists", "data"):
            (base / name).mkdir()
        for target, value in ((album_art, base / "albums"), (client, base / "artists")):
            p = mock.patch.object(target, "CACHE_DIR", value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(album_tags, "CACHE_PATH", base / "album_tags.json")      # 앨범 태그 캐시도 진짜 backend/cache 를 건드리지 않게
        p.start()
        self.addCleanup(p.stop)
        self.data = base / "data"
        self.seen = []

    def tearDown(self):
        self.tmp.cleanup()

    def get(self, url, params=None, headers=None, timeout=None):
        self.seen.append(("GET", url, dict(params or {}), headers))
        if url.endswith("/listens"):
            if params["max_ts"] > 1_790_000_000:
                return Resp(200, {"payload": {"listens": [listen("A", "New", "Alb", rec=REC2, ts=1_790_000_000)]}})
            return Resp(200, {"payload": {"listens": []}})
        if "metadata/release_group" in url:
            return Resp(200, {RG: {"release_group": {"name": "Alb", "caa_id": 7, "caa_release_mbid": "rel"}}})
        if "metadata/artist" in url:
            return Resp(200, [{"artist_mbid": ART, "tag": {"artist": [{"tag": "pop", "count": 2, "genre_mbid": "g"}]}}])
        raise AssertionError(url)

    def post(self, url, json=None, headers=None, timeout=None):
        self.seen.append(("POST", url, json, headers))
        return Resp(200, {REC2: {"recording": {"length": 200000}}})

    def test_no_listenbrainz_settings_does_nothing(self):
        r = ffl.run(self.data, get=self.fail, post=self.fail)
        self.assertTrue(r["ok"])
        self.assertTrue(r["skipped"])

    def fail(self, *a, **k):
        raise AssertionError("network")

    def test_full_scan_then_incremental_with_user_agent(self):
        r = ffl.run(self.data, username="me", get=self.get, post=self.post, sleep=lambda s: None, now=lambda: 1_800_000_000)
        self.assertEqual((r["ok"], r["full"], r["durations"], r["covers"], r["tags"]), (True, True, 1, 1, 1))
        self.assertTrue(all(h["User-Agent"].startswith("AnalyseYourMusic/") for *_, h in self.seen))
        self.assertNotIn("Authorization", self.seen[0][3])                                # 토큰이 없으면 보내지 않는다
        self.assertEqual(ffl.load_state(self.data), {"scanned_until": 1_800_000_000})
        self.seen.clear()
        r = ffl.run(self.data, username="me", get=self.get, post=self.post, sleep=lambda s: None, now=lambda: 1_800_100_000)
        self.assertFalse(r["full"])
        self.assertEqual((r["durations"], r["covers"], r["tags"]), (0, 0, 0))             # 이미 채운 것은 다시 묻지 않는다
        self.assertEqual([m for m, *_ in self.seen], ["GET"])                              # 청취 목록 한 번만

    def test_fetch_failure_writes_nothing(self):
        r = ffl.run(self.data, username="me", get=lambda *a, **k: Resp(404, {}), post=self.fail, sleep=lambda s: None)
        self.assertFalse(r["ok"])
        self.assertEqual(ffl.load_state(self.data), {})

    def test_step_failure_keeps_other_steps_and_does_not_advance_state(self):
        def post(url, json=None, headers=None, timeout=None):
            return Resp(503, None)
        r = ffl.run(self.data, username="me", get=self.get, post=post, sleep=lambda s: None, now=lambda: 1_800_000_000)
        self.assertFalse(r["ok"])
        self.assertIn("durations", r["error"])
        self.assertEqual((r["covers"], r["tags"]), (1, 1))
        self.assertEqual(ffl.load_state(self.data), {})


class FetcherHeaderTest(unittest.TestCase):
    def test_headers_always_carry_user_agent(self):
        self.assertEqual(set(fl._headers(None)), {"User-Agent"})
        self.assertEqual(fl._headers("t")["Authorization"], "Token t")


if __name__ == "__main__":
    unittest.main()

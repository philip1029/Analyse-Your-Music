import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.lastfm import track_preview as tp  # noqa: E402


def deezer(title, artist, preview="https://cdn/p.mp3", id_=1, short=None, album="", rank=0):
    return {"id": id_, "title": title, "title_short": short or title, "preview": preview, "artist": {"name": artist}, "album": {"title": album}, "rank": rank}


class FakeResp:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


class PickTest(unittest.TestCase):
    def test_requires_same_artist_and_title(self):
        r = [deezer("Wish You Were Here", "Pink Floyd")]
        self.assertIsNotNone(tp._pick("Pink Floyd", "Wish You Were Here", r))
        self.assertIsNone(tp._pick("Pink Floyd", "Time", r))                      # 비슷한 다른 곡은 고르지 않는다
        self.assertIsNone(tp._pick("Someone Else", "Wish You Were Here", r))      # 아티스트가 다르면 쓰지 않는다

    def test_ignores_case_punctuation_and_version_tail(self):
        r = [deezer("Time - 2011 Remaster", "pink floyd", short="Time")]
        self.assertIsNotNone(tp._pick("Pink Floyd", "TIME", r))
        r2 = [deezer("Time", "Pink Floyd")]
        self.assertIsNotNone(tp._pick("Pink Floyd", "Time (Remastered 2011)", r2))

    def test_other_versions_are_not_the_same_recording(self):
        for tail in ("(Instrumental Remix from CLANNAD)", "(Live at X 2008)", "- TV Size", "[Off Vocal]"):
            self.assertIsNone(tp._pick("Key", "Chiisana Tenohira", [deezer(f"Chiisana Tenohira {tail}", "Key")]), tail)
        self.assertIsNotNone(tp._pick("Key", "Chiisana Tenohira (Live)", [deezer("Chiisana Tenohira (Live)", "Key")]))   # 내 쪽도 같은 버전이면 맞다
        self.assertIsNone(tp._pick("Key", "Time", [deezer("Time (Live)", "Key")]))
        self.assertIsNone(tp._pick("Key", "Time (Live)", [deezer("Time", "Key")]))                                  # 내 쪽만 버전이면 원곡을 쓰지 않는다

    def test_prefers_same_album_then_rank(self):
        r = [deezer("Time", "A", id_=1, album="Best Of", rank=900), deezer("Time", "A", id_=2, album="Original", rank=10), deezer("Time", "A", id_=3, album="Other", rank=500)]
        self.assertEqual(tp._pick("A", "Time", r, "original")["id"], 2)
        self.assertEqual(tp._pick("A", "Time", r)["id"], 1)

    def test_skips_results_without_preview(self):
        r = [deezer("Time", "Pink Floyd", preview=""), deezer("Time", "Pink Floyd", preview="https://cdn/ok.mp3", id_=2)]
        self.assertEqual(tp._pick("Pink Floyd", "Time", r)["id"], 2)


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(tp, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        s = mock.patch.object(tp.time, "sleep", lambda *_: None)
        s.start()
        self.addCleanup(s.stop)

    def test_found_is_cached(self):
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"data": [deezer("Time", "Pink Floyd")]})) as g:
            first = tp.get_track_preview("Pink Floyd", "Time")
            second = tp.get_track_preview("Pink Floyd", "Time")
        self.assertEqual(first["url"], "https://cdn/p.mp3")
        self.assertTrue(second["cached"])
        self.assertEqual(g.call_count, 1)

    def test_miss_is_cached_but_transient_error_is_not(self):
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"data": []})):
            self.assertIsNone(tp.get_track_preview("A", "B")["url"])
        with mock.patch.object(tp.requests, "get", side_effect=AssertionError("다시 찾으면 안 된다")):
            self.assertTrue(tp.get_track_preview("A", "B")["cached"])
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"error": {"code": 4}})):
            self.assertFalse(tp.get_track_preview("C", "D")["cached"])
        self.assertFalse(tp._cache_path("C", "D").exists())

    def test_expired_url_is_refreshed_by_track_id(self):
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"data": [deezer("Time", "Pink Floyd")]})):
            tp.get_track_preview("Pink Floyd", "Time")
        path = tp._cache_path("Pink Floyd", "Time")
        old = tp.json.loads(path.read_text(encoding="utf-8"))
        old["url_at"] = int(time.time()) - tp.REFRESH_SECONDS - 10
        path.write_text(tp.json.dumps(old), encoding="utf-8")
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"id": 1, "preview": "https://cdn/new.mp3"})) as g:
            out = tp.get_track_preview("Pink Floyd", "Time")
        self.assertEqual(out["url"], "https://cdn/new.mp3")
        self.assertIn("/track/1", g.call_args[0][0])

    def test_old_rule_cache_is_discarded(self):
        tp._write(tp._cache_path("A", "B"), {"artist": "A", "track": "B", "id": 9, "url": "https://old.mp3", "url_at": int(time.time()), "fetched_at": int(time.time())})
        with mock.patch.object(tp.requests, "get", return_value=FakeResp({"data": []})) as g:
            self.assertIsNone(tp.get_track_preview("A", "B")["url"])
        self.assertTrue(g.called)

    def test_empty_names_do_not_call_network(self):
        with mock.patch.object(tp.requests, "get", side_effect=AssertionError):
            self.assertIsNone(tp.get_track_preview("", "x")["url"])


if __name__ == "__main__":
    unittest.main()

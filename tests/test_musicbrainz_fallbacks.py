"""Last.fm 없이(또는 Pro 오류일 때) 곡 길이·태그·커버를 MusicBrainz / Cover Art Archive 로 채우는 경로 테스트. 네트워크 없음.
    python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import musicbrainz as mbm  # noqa: E402
from app.lastfm import album_art, client, image_proxy  # noqa: E402


class Resp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self.data, self.headers = status, data, headers or {}

    def json(self):
        if self.data is None:
            raise ValueError
        return self.data


class PureRulesTest(unittest.TestCase):
    def test_pick_length_majority_with_tolerance(self):
        self.assertEqual(mbm.pick_length([200, 201, 199, 260]), 199)       # 199·200·201 이 한 묶음, 동률이면 짧은 값
        self.assertEqual(mbm.pick_length([300]), 300)
        self.assertIsNone(mbm.pick_length([]))

    def test_norm_folds_latin_accents_but_keeps_kana_and_hangul(self):
        self.assertEqual(mbm.norm("Les Rallizes Dénudés"), mbm.norm("Les Rallizes Denudes"))
        self.assertEqual(mbm.norm("L’Épice"), "lepice")
        self.assertNotEqual(mbm.norm("が"), mbm.norm("か"))                    # 탁점은 다른 글자다
        self.assertEqual(mbm.norm("한글 이름"), "한글이름")

    def test_scale_tags_to_0_100(self):
        out = mbm.scale_tags([{"name": "Shoegaze", "count": 8}, {"name": "emo", "count": 4}, {"name": "x", "count": 0}])
        self.assertEqual(out, [{"name": "shoegaze", "count": 100}, {"name": "emo", "count": 50}])

    def test_artist_match_rules(self):
        self.assertTrue(mbm.artist_matches("Have a Nice Life", "Have A Nice Life"))
        self.assertTrue(mbm.artist_matches("VISUAL ARTS / Key", "LIA & VISUAL ARTS / Key"))
        self.assertFalse(mbm.artist_matches("Low", "Lowell"[:2]))              # 2글자 이하 부분 일치는 안 됨

    def test_rate_limit_is_shared(self):
        t = [0.0]
        slept = []
        c1 = mbm.MusicBrainz(session=mock.Mock(), gap=1.0, sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)), now=lambda: t[0])
        c2 = mbm.MusicBrainz(session=mock.Mock(), gap=1.0, sleep=c1.sleep, now=c1.now)
        mbm._last[0] = -10
        c1._wait_turn()
        c2._wait_turn()                                                      # 다른 객체여도 같은 간격을 지킨다
        self.assertEqual(slept, [1.0])


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params))
        for prefix, resp in self.routes:
            if url.startswith(prefix):
                return resp(params) if callable(resp) else resp
        return Resp(404)

    def head(self, url, headers=None, timeout=None, allow_redirects=False):
        self.calls.append(("HEAD", url))
        for prefix, resp in self.routes:
            if url.startswith(prefix):
                return resp(None) if callable(resp) else resp
        return Resp(404)


def mb_with(routes):
    return mbm.MusicBrainz(session=FakeSession(routes), gap=0, sleep=lambda s: None)


class MusicBrainzLookupsTest(unittest.TestCase):
    def test_recording_length_only_from_matching_title_and_artist(self):
        mb = mb_with([(mbm.API + "recording/", Resp(200, {"recordings": [
            {"title": "Airbag", "length": 284000, "artist-credit": [{"name": "Radiohead"}]},
            {"title": "Airbag", "length": 285000, "artist-credit": [{"name": "Radiohead"}]},
            {"title": "Airbag (live)", "length": 400000, "artist-credit": [{"name": "Radiohead"}]},
            {"title": "Airbag", "length": 100000, "artist-credit": [{"name": "Someone Else"}]},
        ]}))])
        self.assertEqual(mb.recording_length("Radiohead", "Airbag"), ("ok", 284))

    def test_cover_url_checks_art_exists(self):
        rg = {"release-groups": [{"id": "rg1", "title": "OK Computer", "artist-credit": [{"name": "Radiohead"}]}]}
        mb = mb_with([(mbm.API + "release-group/", Resp(200, rg)), (mbm.CAA + "release-group/rg1", Resp(307))])
        self.assertEqual(mb.cover_url("Radiohead", "OK Computer"), ("ok", mbm.CAA + "release-group/rg1/front-500"))
        mb = mb_with([(mbm.API + "release-group/", Resp(200, rg)), (mbm.CAA, Resp(404))])
        self.assertEqual(mb.cover_url("Radiohead", "OK Computer"), ("ok", None))

    def test_artist_tags_prefers_genres_and_requires_exact_name(self):
        routes = [(mbm.API + "artist/a1", Resp(200, {"genres": [{"name": "shoegaze", "count": 4}], "tags": [{"name": "korean", "count": 9}]})),
                  (mbm.API + "artist/", Resp(200, {"artists": [{"id": "a1", "name": "파란노을", "score": 100}]}))]
        self.assertEqual(mb_with(routes).artist_tags("파란노을"), ("ok", [{"name": "shoegaze", "count": 100}]))
        routes[1] = (mbm.API + "artist/", Resp(200, {"artists": [{"id": "a1", "name": "Other", "score": 100}]}))
        self.assertEqual(mb_with(routes).artist_tags("파란노을"), ("ok", []))

    def test_service_unavailable_is_transient(self):
        mb = mb_with([(mbm.API, Resp(503))])
        self.assertEqual(mb.recording_length("A", "B"), ("error", None))


class TagCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(client, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        client._lastfm_paused_until[0] = 0

    def fake_mb(self, tags, status="ok"):
        m = mock.Mock()
        m.artist_tags.return_value = (status, tags)
        return m

    def test_japanese_only_names_no_longer_share_one_file(self):
        a, b = client._slugify("近藤浩治"), client._slugify("やなぎなぎ")
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("n_"))
        self.assertEqual(client._slugify("파란노을"), "파란노을")              # 한글·영문 이름은 예전과 같다

    def test_without_key_uses_musicbrainz_and_caches(self):
        mb = self.fake_mb([{"name": "shoegaze", "count": 100}])
        self.assertEqual(client.get_artist_top_tags("A", None, mb=mb), [{"name": "shoegaze", "count": 100}])
        self.assertFalse(client.needs_fetch("A"))
        self.assertEqual(client.get_artist_top_tags("A", None, mb=self.fake_mb([])), [{"name": "shoegaze", "count": 100}])

    def test_pro_error_is_not_cached_as_no_tags(self):
        mb = self.fake_mb([{"name": "idm", "count": 100}])
        with mock.patch.object(client.requests, "get") as get:
            get.return_value.json.return_value = {"error": 33, "message": "Pro Required"}
            self.assertEqual(client.get_artist_top_tags("B", "key", mb=mb), [{"name": "idm", "count": 100}])
            client.get_artist_top_tags("C", "key", mb=mb)
            self.assertEqual(get.call_count, 1)                                  # 거절 뒤에는 한동안 Last.fm 을 부르지 않는다

    def test_musicbrainz_error_is_not_cached(self):
        self.assertEqual(client.get_artist_top_tags("D", None, mb=self.fake_mb([], "error")), [])
        self.assertTrue(client.needs_fetch("D"))

    def test_old_empty_lastfm_result_gets_one_musicbrainz_retry(self):
        path = client._cache_path("E")
        path.write_text("[]", encoding="utf-8")
        os.utime(path, (client.MB_FALLBACK_SINCE - 100, client.MB_FALLBACK_SINCE - 100))
        self.assertTrue(client.needs_fetch("E"))
        self.assertEqual(client.get_artist_top_tags("E", None, mb=self.fake_mb([])), [])
        self.assertFalse(client.needs_fetch("E"))                                # 한 번 다시 찾아봤으면 그만


class AlbumArtTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(album_art, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        album_art._lastfm_paused_until[0] = 0

    def fake_mb(self, url, status="ok"):
        m = mock.Mock()
        m.cover_url.return_value = (status, url)
        return m

    def test_without_key_uses_cover_art_archive(self):
        res = album_art.get_album_art("A", "Al", None, mb=self.fake_mb("https://coverartarchive.org/release-group/x/front-500"))
        self.assertEqual(res["url"], "https://coverartarchive.org/release-group/x/front-500")
        self.assertTrue(album_art.get_album_art("A", "Al", None, mb=self.fake_mb(None))["cached"])

    def test_pro_error_falls_back_and_pauses_lastfm(self):
        mb = self.fake_mb("https://coverartarchive.org/release-group/y/front-500")
        with mock.patch.object(album_art.requests, "get") as get:
            get.return_value.json.return_value = {"error": 33}
            self.assertEqual(album_art.get_album_art("B", "Al", "key", mb=mb)["url"], mb.cover_url.return_value[1])
            album_art.get_album_art("C", "Al", "key", mb=mb)
            self.assertEqual(get.call_count, 1)

    def test_lastfm_without_image_tries_cover_art_archive(self):
        mb = self.fake_mb("https://coverartarchive.org/release-group/z/front-500")
        with mock.patch.object(album_art.requests, "get") as get, mock.patch.object(album_art.time, "sleep"):
            get.return_value.json.return_value = {"album": {"image": []}}
            self.assertEqual(album_art.get_album_art("D", "Al", "key", mb=mb)["url"], mb.cover_url.return_value[1])

    def test_transient_musicbrainz_error_is_not_cached(self):
        self.assertFalse(album_art.get_album_art("E", "Al", None, mb=self.fake_mb(None, "error"))["cached"])
        self.assertIsNone(album_art.cached_state("E", "Al"))


class ImageProxyTest(unittest.TestCase):
    def test_cover_art_archive_hosts_allowed(self):
        self.assertTrue(image_proxy.is_allowed("https://coverartarchive.org/release-group/x/front-500"))
        self.assertTrue(image_proxy.is_allowed("https://ia800500.us.archive.org/x.jpg"))
        self.assertFalse(image_proxy.is_allowed("https://archive.org.evil.com/x.jpg"))

    def test_follows_redirects_only_to_allowed_hosts(self):
        class R:
            def __init__(self, status, headers=None, body=b"img"):
                self.status_code, self.headers, self.body = status, headers or {}, body

            def iter_content(self, n):
                yield self.body

            def close(self):
                pass

        hops = {"https://coverartarchive.org/a": R(307, {"location": "https://ia1.us.archive.org/a.jpg"}),
                "https://ia1.us.archive.org/a.jpg": R(200, {"content-type": "image/jpeg"})}
        with mock.patch.object(image_proxy.requests, "get", side_effect=lambda url, **k: hops[url]):
            self.assertEqual(image_proxy.fetch_image("https://coverartarchive.org/a"), (b"img", "image/jpeg"))
        evil = {"https://coverartarchive.org/b": R(307, {"location": "http://127.0.0.1:8000/api/config"})}
        with mock.patch.object(image_proxy.requests, "get", side_effect=lambda url, **k: evil[url]):
            with self.assertRaises(ValueError):
                image_proxy.fetch_image("https://coverartarchive.org/b")


if __name__ == "__main__":
    unittest.main()

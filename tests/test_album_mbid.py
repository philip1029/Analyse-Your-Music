"""앨범 MusicBrainz 직접 지정(backend/app/album_mbid.py) 테스트. 임시 폴더와 가짜 MusicBrainz 만 쓴다 (네트워크 없음). 실행:
    .venv/bin/python -m unittest discover -s tests
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import album_mbid, album_years  # noqa: E402
from app.lastfm import album_art  # noqa: E402

ID1 = "055be730-dcad-31bf-b550-45ba9c202aa3"
ID2 = "8b7c6e7f-88ba-3db6-80ba-d9a088222ba3"


class FakeMB:
    """release_group_info / cover_url_for_id 만 흉내 낸다. infos: {id: (상태, 정보)}, covers: {id: (상태, 주소)}."""

    def __init__(self, infos=None, covers=None):
        self.infos, self.covers, self.calls = infos or {}, covers or {}, []

    def release_group_info(self, mbid):
        self.calls.append(("info", mbid))
        return self.infos.get(mbid, ("notfound", None))

    def cover_url_for_id(self, mbid):
        self.calls.append(("cover", mbid))
        return self.covers.get(mbid, ("ok", None))


class ParseTest(unittest.TestCase):
    def test_id_or_release_group_url(self):
        self.assertEqual(album_mbid.parse_id(f"https://musicbrainz.org/release-group/{ID1}"), ID1)
        self.assertEqual(album_mbid.parse_id(f"  {ID1.upper()}  "), ID1)
        self.assertEqual(album_mbid.parse_id(f"https://musicbrainz.org/release-group/{ID1}/"), ID1)

    def test_other_urls_and_garbage_are_rejected(self):
        for bad in (f"https://musicbrainz.org/release/{ID1}", f"https://musicbrainz.org/artist/{ID1}", "abc", "", None, ID1[:-1]):
            with self.assertRaises(ValueError, msg=str(bad)):
                album_mbid.parse_id(bad)


class RulesFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "rules" / "album_mbid.txt"

    def test_set_get_replace_and_clear_keep_other_lines(self):
        self.path.parent.mkdir()
        self.path.write_text(f"# 설명\nBeta :: B1 -> {ID2}\n", encoding="utf-8")
        album_mbid.set_mapping("The Beatles", "The Beatles", f"https://musicbrainz.org/release-group/{ID1}", self.path)
        self.assertEqual(album_mbid.get("the beatles", "THE BEATLES", self.path), ID1)          # 대소문자·기호 무시
        album_mbid.set_mapping("The Beatles", "The Beatles", ID2, self.path)                    # 교체 (줄이 늘지 않는다)
        self.assertEqual(self.path.read_text(encoding="utf-8").count("The Beatles ::"), 1)
        self.assertEqual(album_mbid.get("The Beatles", "The Beatles", self.path), ID2)
        album_mbid.set_mapping("The Beatles", "The Beatles", None, self.path)
        self.assertIsNone(album_mbid.get("The Beatles", "The Beatles", self.path))
        self.assertIn("# 설명", self.path.read_text(encoding="utf-8"))
        self.assertEqual(album_mbid.get("Beta", "B1", self.path), ID2)

    def test_wildcard_artist_and_bad_lines_are_skipped(self):
        self.path.parent.mkdir()
        self.path.write_text(f"* :: Abbey Road -> {ID1}\nbroken line\nX :: Y -> not-an-id\n", encoding="utf-8")
        self.assertEqual(album_mbid.get("Anyone", "abbey road", self.path), ID1)
        self.assertIsNone(album_mbid.get("X", "Y", self.path))

    def test_bad_names_write_nothing(self):
        with self.assertRaises(ValueError):
            album_mbid.set_mapping("A :: B", "C", ID1, self.path)
        with self.assertRaises(ValueError):
            album_mbid.set_mapping("A", "C", "not an id", self.path)
        self.assertFalse(self.path.exists())

    def test_missing_file_reads_as_empty(self):
        self.assertEqual(album_mbid.load(self.path), {})


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rules, self.years, self.art = root / "album_mbid.txt", root / "album_years.json", root / "art.json"
        self.info = {"title": "The Beatles", "artist": "The Beatles", "type": "Album", "year": 1968}
        self.mb = FakeMB({ID1: ("ok", self.info)}, {ID1: ("ok", f"https://coverartarchive.org/release-group/{ID1}/front-500")})

    def run_apply(self, mbid=ID1, mb=None):
        return album_mbid.apply("The Beatles", "The Beatles", mbid, mb or self.mb, self.years, self.art, self.rules, now=1000)

    def test_saves_rule_year_and_cover(self):
        r = self.run_apply()
        self.assertEqual((r["mbid"], r["year"]), (ID1, 1968))
        self.assertEqual(album_mbid.get("The Beatles", "The Beatles", self.rules), ID1)
        entry = album_years.load_cache(self.years)[album_years.cache_key("The Beatles", "The Beatles")]
        self.assertEqual((entry["year"], entry["src"], entry["mbid"]), (1968, album_mbid.SRC, ID1))
        cover = json.loads(self.art.read_text(encoding="utf-8"))
        self.assertEqual((cover["url"], cover["src"]), (f"https://coverartarchive.org/release-group/{ID1}/front-500", f"{album_mbid.SRC}:{ID1}"))

    def test_the_pinned_year_is_not_chosen_again_by_the_auto_lookup(self):
        self.run_apply()
        entry = album_years.load_cache(self.years)[album_years.cache_key("The Beatles", "The Beatles")]
        self.assertFalse(album_years.needs_lookup(entry))

    def test_unknown_id_and_temporary_errors_write_nothing(self):
        with self.assertRaises(ValueError):
            self.run_apply(ID2)                                              # 없는 ID
        with self.assertRaises(ValueError):
            self.run_apply(mb=FakeMB({ID1: ("error", None)}))                # MusicBrainz 일시 오류
        with self.assertRaises(ValueError):
            self.run_apply(mb=FakeMB({ID1: ("ok", self.info)}, {ID1: ("error", None)}))    # 커버 서버 일시 오류
        self.assertFalse(self.rules.exists() or self.years.exists() or self.art.exists())

    def test_id_without_cover_still_saves_rule_and_year_but_keeps_old_cover(self):
        self.art.write_text(json.dumps({"url": "https://old/x.jpg", "src": "coverartarchive"}), encoding="utf-8")
        r = self.run_apply(mb=FakeMB({ID1: ("ok", self.info)}))
        self.assertIsNone(r["cover_url"])
        self.assertEqual(json.loads(self.art.read_text(encoding="utf-8"))["url"], "https://old/x.jpg")
        self.assertEqual(album_mbid.get("The Beatles", "The Beatles", self.rules), ID1)

    def test_id_without_year_does_not_touch_the_year_cache(self):
        mb = FakeMB({ID1: ("ok", {**self.info, "year": None})}, {})
        self.run_apply(mb=mb)
        self.assertFalse(self.years.exists())

    def test_clearing_removes_only_what_the_id_wrote(self):
        self.run_apply()
        r = self.run_apply(None)
        self.assertIsNone(r["mbid"])
        self.assertIsNone(album_mbid.get("The Beatles", "The Beatles", self.rules))
        self.assertEqual(album_years.load_cache(self.years), {})
        self.assertFalse(self.art.exists())
        # 다른 출처로 채운 값은 지우지 않는다
        album_years.save_cache(self.years, {album_years.cache_key("The Beatles", "The Beatles"): {"year": 1967, "src": "musicbrainz"}})
        self.art.write_text(json.dumps({"url": "https://other", "src": "lastfm"}), encoding="utf-8")
        self.run_apply(None)
        self.assertEqual(album_years.load_cache(self.years)[album_years.cache_key("The Beatles", "The Beatles")]["year"], 1967)
        self.assertTrue(self.art.exists())


class PinnedCoverTest(unittest.TestCase):
    """get_album_art: 직접 지정한 앨범은 이름 검색(mb.cover_url)을 부르지 않고 그 ID 의 커버를 쓴다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(album_art, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def test_uses_pinned_id_instead_of_name_search(self):
        mb = mock.Mock()
        mb.cover_url_for_id.return_value = ("ok", "https://caa/pinned")
        mb.cover_url.side_effect = AssertionError("이름 검색을 부르면 안 된다")
        with mock.patch.object(album_mbid, "get", return_value=ID1):
            r = album_art.get_album_art("The Beatles", "The Beatles", None, mb)
            again = album_art.get_album_art("The Beatles", "The Beatles", None, mb)
        self.assertEqual(r, {"url": "https://caa/pinned", "cached": False})
        self.assertEqual(again, {"url": "https://caa/pinned", "cached": True})
        self.assertEqual(mb.cover_url_for_id.call_count, 1)

    def test_pinned_id_beats_an_older_cached_cover(self):
        path = album_art._cache_path("The Beatles", "The Beatles")
        path.write_text(json.dumps({"url": "https://old", "src": "coverartarchive", "fetched_at": 9e12}), encoding="utf-8")
        mb = mock.Mock()
        mb.cover_url_for_id.return_value = ("ok", "https://caa/pinned")
        with mock.patch.object(album_mbid, "get", return_value=ID1):
            self.assertEqual(album_art.get_album_art("The Beatles", "The Beatles", None, mb)["url"], "https://caa/pinned")

    def test_temporary_error_is_not_cached_and_no_cover_falls_back(self):
        mb = mock.Mock()
        mb.cover_url_for_id.return_value = ("error", None)
        with mock.patch.object(album_mbid, "get", return_value=ID1):
            self.assertEqual(album_art.get_album_art("A", "B", None, mb), {"url": None, "cached": False})
        self.assertFalse(album_art._cache_path("A", "B").exists())
        mb2 = mock.Mock()
        mb2.cover_url_for_id.return_value = ("ok", None)
        mb2.cover_url.return_value = ("ok", "https://caa/by-name")
        with mock.patch.object(album_mbid, "get", return_value=ID1), mock.patch("app.album_years.album_variants", lambda a: [a]):
            self.assertEqual(album_art.get_album_art("A", "B", None, mb2)["url"], "https://caa/by-name")

    def test_without_a_pin_nothing_changes(self):
        mb = mock.Mock()
        mb.cover_url.return_value = ("ok", "https://caa/by-name")
        with mock.patch.object(album_mbid, "get", return_value=None), mock.patch("app.album_years.album_variants", lambda a: [a]):
            self.assertEqual(album_art.get_album_art("A", "B", None, mb)["url"], "https://caa/by-name")
        mb.cover_url_for_id.assert_not_called()


class EndpointTest(unittest.TestCase):
    def test_get_returns_the_saved_id_without_network(self):
        from app import main
        with mock.patch.object(album_mbid, "get", return_value=ID1):
            self.assertEqual(main.album_mbid_get("A", "B"), {"mbid": ID1})

    def test_set_reports_errors_as_json_and_releases_the_lock(self):
        from app import main
        with tempfile.TemporaryDirectory() as d, mock.patch.object(main, "DATA_DIR", Path(d)):
            r = main.album_mbid_set(main.AlbumMbidBody(artist="A", album="B", mbid="garbage"))
            self.assertIn("error", r)
            self.assertFalse((Path(d) / album_years.LOCK_NAME).exists())


if __name__ == "__main__":
    unittest.main()

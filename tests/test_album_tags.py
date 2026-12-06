"""앨범 장르 태그 캐시와 채우기 테스트 (가짜 request, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app import album_tags, listenbrainz_meta as lbm  # noqa: E402

NOW = 1_800_000_000


def tag(name, count, genre=True):
    return {"tag": name, "count": count, **({"genre_mbid": f"g-{name}"} if genre else {})}


def group(name, rg_tags=(), artist_tags=()):
    return {"release_group": {"name": name}, "tag": {"release_group": list(rg_tags), "artist": list(artist_tags)}}


def collected(*albums):
    """albums: (artist, album, {rg: 표})"""
    c = lbm.Collected()
    for artist, album, votes in albums:
        for rg, n in votes.items():
            c.albums[(artist, album)][rg] += n
    return c


class FakeRequest:
    def __init__(self, groups):
        self.groups, self.calls = groups, []

    def __call__(self, method, url, payload):
        self.calls.append((method, url, dict(payload)))
        return {rg: self.groups[rg] for rg in payload["release_group_mbids"].split(",") if rg in self.groups}


class TagListTest(unittest.TestCase):
    def test_uses_album_tags_not_artist_tags_and_prefers_genres(self):
        info = group("X", rg_tags=[tag("rock", 25), tag("70s", 9, genre=False), tag("art rock", 17)], artist_tags=[tag("jazz", 99)])
        self.assertEqual(lbm.album_tag_list(info), [{"name": "rock", "count": 100}, {"name": "art rock", "count": 68}])

    def test_falls_back_to_plain_tags_when_no_genre(self):
        self.assertEqual(lbm.album_tag_list(group("X", rg_tags=[tag("mellow", 4, genre=False)])), [{"name": "mellow", "count": 100}])

    def test_no_tags(self):
        self.assertEqual(lbm.album_tag_list(group("X")), [])
        self.assertEqual(lbm.album_tag_list({"release_group": {"name": "X"}}), [])


class FillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "album_tags.json"

    def tearDown(self):
        self.tmp.cleanup()

    def fill(self, c, request, now=NOW):
        return lbm.fill_album_tags(c, request, path=self.path, now=now)

    def test_saves_tags_for_albums_whose_name_matches(self):
        c = collected(("Pink Floyd", "The Dark Side of the Moon", {"rg1": 3}), ("Pink Floyd", "Meddle", {"rg2": 2}))
        req = FakeRequest({"rg1": group("The Dark Side Of The Moon", [tag("rock", 10)]), "rg2": group("Obscured by Clouds", [tag("rock", 5)])})
        self.assertEqual(self.fill(c, req), 1)                                          # rg2 는 이름이 달라서 저장하지 않는다
        cache = album_tags.load_cache(self.path)
        self.assertEqual(list(cache), [album_tags.cache_key("Pink Floyd", "The Dark Side of the Moon")])
        self.assertEqual(cache[next(iter(cache))]["tags"], [{"name": "rock", "count": 100}])
        method, url, payload = req.calls[0]
        self.assertEqual((method, payload["inc"]), ("GET", "tag"))
        self.assertTrue(url.endswith("metadata/release_group/"))

    def test_batches_of_forty_and_votes_pick_the_matching_group(self):
        albums = [(f"A{i}", f"Album {i}", {f"rg{i}": 1}) for i in range(45)]
        groups = {f"rg{i}": group(f"Album {i}", [tag("rock", 3)]) for i in range(45)}
        req = FakeRequest(groups)
        self.assertEqual(self.fill(collected(*albums), req), 45)
        self.assertEqual([len(p["release_group_mbids"].split(",")) for _, _, p in req.calls], [40, 5])

        c = collected(("A", "Real", {"wrong": 5, "right": 2}))                          # 표가 많아도 이름이 안 맞는 것은 건너뛴다
        self.assertEqual(self.fill(c, FakeRequest({"wrong": group("Other", [tag("pop", 1)]), "right": group("Real", [tag("rock", 1)])})), 1)
        self.assertEqual(album_tags.AlbumTagLookup(self.path).get("A", "Real")[0]["name"], "rock")

    def test_known_albums_are_not_requested_again(self):
        c = collected(("A", "X", {"rg": 1}))
        req = FakeRequest({"rg": group("X", [tag("rock", 1)])})
        self.fill(c, req)
        req2 = FakeRequest({"rg": group("X", [tag("pop", 1)])})
        self.assertEqual(self.fill(c, req2), 0)
        self.assertEqual(req2.calls, [])
        self.assertEqual(album_tags.AlbumTagLookup(self.path).get("A", "X")[0]["name"], "rock")

    def test_empty_result_is_remembered_then_retried_after_a_month(self):
        c = collected(("A", "X", {"rg": 1}))
        self.assertEqual(self.fill(c, FakeRequest({"rg": group("X")})), 1)
        lookup = album_tags.AlbumTagLookup(self.path)
        self.assertEqual(lookup.get("A", "X"), [])                                      # 확인했는데 태그 없음 (None 과 다르다)
        self.assertIsNone(lookup.get("A", "Never"))
        again = FakeRequest({"rg": group("X", [tag("rock", 1)])})
        self.assertEqual(self.fill(c, again, now=NOW + 86400), 0)
        self.assertEqual(again.calls, [])
        self.assertEqual(self.fill(c, again, now=NOW + album_tags.RETRY_EMPTY_DAYS * 86400), 1)
        self.assertEqual(album_tags.AlbumTagLookup(self.path).get("A", "X")[0]["name"], "rock")

    def test_missing_in_response_is_not_cached(self):
        c = collected(("A", "X", {"rg": 1}))
        self.assertEqual(self.fill(c, FakeRequest({})), 0)
        self.assertFalse(self.path.exists())

    def test_partial_results_are_kept_when_a_request_fails(self):
        albums = [(f"A{i}", f"Album {i}", {f"rg{i}": 1}) for i in range(45)]
        groups = {f"rg{i}": group(f"Album {i}", [tag("rock", 3)]) for i in range(45)}

        class Boom(Exception):
            pass

        calls = []

        def request(method, url, payload):
            calls.append(1)
            if len(calls) == 2:
                raise Boom()
            return {rg: groups[rg] for rg in payload["release_group_mbids"].split(",")}

        with self.assertRaises(Boom):
            lbm.fill_album_tags(collected(*albums), request, path=self.path, now=NOW)
        self.assertEqual(len(album_tags.load_cache(self.path)), 40)                     # 첫 묶음은 남는다

    def test_lookup_survives_a_broken_or_missing_file(self):
        self.path.write_text("not json", encoding="utf-8")
        self.assertIsNone(album_tags.AlbumTagLookup(self.path).get("A", "X"))
        self.assertEqual(album_tags.load_cache(Path(self.tmp.name) / "none.json"), {})


class ScriptStepTest(unittest.TestCase):
    def test_script_reports_album_tags_in_result(self):
        import fill_from_listenbrainz as ffl
        with tempfile.TemporaryDirectory() as d:
            result = ffl.run(d)                                                          # 토큰·유저네임 없음 → 아무것도 하지 않는다
        self.assertEqual((result["album_tags"], result["skipped"]), (0, "ListenBrainz 설정 없음"))


if __name__ == "__main__":
    unittest.main()

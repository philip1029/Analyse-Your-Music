"""import_lastfm_export 테스트 (합성 데이터). 실행:
    python3 -m unittest discover -s tests -v
"""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import import_lastfm_export as imp  # noqa: E402

T = 1_795_000_000


def track(uts, name, artist="Ar", nowplaying=False):
    t = {"artist": {"mbid": "", "#text": artist}, "album": {"mbid": "", "#text": "Al"}, "name": name}
    if nowplaying:
        t["@attr"] = {"nowplaying": "true"}
    else:
        t["date"] = {"uts": str(uts), "#text": ""}
    return t


def row(uts, name, source="L"):
    return {"uts": str(uts), "utc_time": "", "artist": "Ar", "album": "Al", "track": name, "source": source}


class LoadTracksTest(unittest.TestCase):
    def test_shapes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_text(json.dumps([{"track": [track(T, "a"), track(T + 1, "b")]}, {"track": track(T + 2, "c")}]), encoding="utf-8")
            self.assertEqual([t["name"] for t in imp.load_tracks(p)], ["a", "b", "c"])
            p.write_text(json.dumps({"recenttracks": {"track": [track(T, "a")]}}), encoding="utf-8")
            self.assertEqual(len(imp.load_tracks(p)), 1)
            p.write_text(json.dumps([[track(T, "a")]]), encoding="utf-8")
            self.assertEqual(len(imp.load_tracks(p)), 1)


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_after_since_and_not_already_recorded(self):
        existing = [row(T, "old"), row(T + 20, "Same Song", source="B")]
        tracks = [track(T - 5, "older"), track(T, "old"), track(T + 10, "gap"), track(T + 20, "same  song"),
                  track(T + 30, "gap2"), track(T + 30, "gap2"), track(0, "np", nowplaying=True)]
        new, stats = imp.plan(tracks, existing, self.dir, since_uts=T)
        self.assertEqual([r["track"] for r in new], ["gap", "gap2"])
        self.assertEqual({r["source"] for r in new}, {"L"})
        self.assertEqual(stats["before_since"], 2)
        self.assertEqual(stats["already_recorded"], 1)
        self.assertEqual(stats["duplicate_in_file"], 1)
        self.assertEqual(stats["no_timestamp_or_nowplaying"], 1)

    def test_preprocess_removed_rows_are_not_readded(self):
        with open(self.dir / "preprocess_removed.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["uts", "artist", "track"])
            w.writeheader()
            w.writerow({"uts": T + 10, "artist": "Ar", "track": "Fake"})
        new, stats = imp.plan([track(T + 10, "fake"), track(T + 11, "real")], [row(T, "x")], self.dir, since_uts=T)
        self.assertEqual([r["track"] for r in new], ["real"])
        self.assertEqual(stats["already_recorded"], 1)


if __name__ == "__main__":
    unittest.main()

"""Apple 재생 수를 곡명만이 아니라 (아티스트, 곡명)으로 세는지 (handoff 작업 7). 합성 Apple 로그와 카탈로그만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import seoul_tz  # noqa: E402,F401

import detect_fake_scrobbles as det  # noqa: E402

DAY = "2026-05-01"
START = int(__import__("datetime").datetime(2026, 5, 1, 3, 0, tzinfo=__import__("datetime").timezone.utc).timestamp())      # KST 12:00


def write_log(path, plays):
    """plays: [(곡명, 앨범)] — 같은 날 PLAY_START 한 번씩."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Event Type", "Song Name", "Album Name", "Event Start Timestamp", "Event End Timestamp", "Play Duration Milliseconds", "Media Duration In Milliseconds"])
        for i, (track, album) in enumerate(plays):
            w.writerow(["PLAY_START", track, album, f"2026-05-01T03:{i:02d}:00Z", f"2026-05-01T03:{i:02d}:00Z", "", 200000])


def catalog(*entries):
    return det.CatalogIndex([{"Title": t, "Artist": a, "Album": al, "Apple Music Track Identifier": "1"} for t, a, al in entries])


def run_of(artist, track, n=3):
    return {"artist": artist, "track": track, "start_uts": START, "end_uts": START + 600, "count": n, "gap": 200}


class AttributionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "Apple Music Play Activity.csv"

    def counts(self, plays):
        write_log(self.log, plays)
        return det.load_apple_activity(str(self.log), {"Intro", "Solo"})[0]

    def test_same_title_by_another_artist_does_not_corroborate(self):
        cat = catalog(("Intro", "Artist X", "Album X"), ("Intro", "Artist Y", "Album Y"))
        counts = self.counts([("Intro", "Album X")])                                   # Apple 은 X 의 Intro 를 한 번 재생
        self.assertEqual(det.apple_corroboration_count(run_of("Artist X", "Intro"), counts, cat), 1)
        self.assertEqual(det.apple_corroboration_count(run_of("Artist Y", "Intro"), counts, cat), 0)       # Y 의 Intro 는 근거가 없다
        self.assertEqual(det.apple_corroboration_count(run_of("Artist Y", "Intro"), counts), 1)            # 카탈로그 없이는 예전처럼 곡명만

    def test_both_artists_plays_are_counted_for_their_own_runs(self):
        cat = catalog(("Intro", "Artist X", "Album X"), ("Intro", "Artist Y", "Album Y"))
        counts = self.counts([("Intro", "Album X"), ("Intro", "Album Y"), ("Intro", "Album Y")])
        self.assertEqual(det.apple_corroboration_count(run_of("Artist X", "Intro"), counts, cat), 1)
        self.assertEqual(det.apple_corroboration_count(run_of("Artist Y", "Intro"), counts, cat), 2)

    def test_unknown_artist_spelling_falls_back_to_title_only(self):
        """카탈로그에 이 아티스트의 곡으로 없으면(표기가 달라서일 수 있다) 빼지 않는다 — 진짜 기록을 지우는 쪽으로 틀리지 않는다."""
        cat = catalog(("Intro", "Artist X", "Album X"), ("Intro", "Artist Y", "Album Y"))
        counts = self.counts([("Intro", "Album X")])
        self.assertEqual(det.apple_corroboration_count(run_of("Artist X feat. Z", "Intro"), counts, cat), 1)

    def test_unknown_album_with_ambiguous_title_is_not_attributed(self):
        cat = catalog(("Intro", "Artist X", "Album X"), ("Intro", "Artist Y", "Album Y"))
        counts = self.counts([("Intro", "")])                                           # 앨범을 몰라 누구 곡인지 가를 수 없다
        self.assertEqual(det.apple_corroboration_count(run_of("Artist Y", "Intro"), counts, cat), 1)

    def test_unique_title_without_album_is_attributed_to_its_only_artist(self):
        cat = catalog(("Solo", "Artist X", "Album X"))
        counts = self.counts([("Solo", "")])
        self.assertEqual(det.apple_corroboration_count(run_of("Artist X", "Solo"), counts, cat), 1)

    def test_old_callers_still_work(self):
        counts, durations, end = det.load_apple_activity(str(self._write_and_path([("Solo", "Album X")])), {"Solo"})
        self.assertEqual(counts[("Solo", DAY)], 1)                                      # 예전과 같은 키로도 읽힌다
        self.assertIsNotNone(end)

    def _write_and_path(self, plays):
        write_log(self.log, plays)
        return self.log


if __name__ == "__main__":
    unittest.main()

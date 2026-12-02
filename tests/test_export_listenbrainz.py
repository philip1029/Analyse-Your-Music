"""export_listenbrainz.build / write_zip 테스트 (합성 데이터). 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

import export_listenbrainz as ex  # noqa: E402

T = 1_790_000_000


def row(uts, track="T", artist="Ar", source="L", album="Al"):
    return {"uts": str(uts), "utc_time": "", "artist": artist, "album": album, "track": track, "source": source}


class BuildTest(unittest.TestCase):
    def test_default_includes_lastfm_and_apple_only(self):
        rows = [row(T + 1, "l"), row(T + 2, "a", source="A"), row(T + 3, "m", source="M"), row(T + 4, "b", source="B")]
        listens, skipped, included = ex.build(rows, estimated=set(), version="1.0")
        self.assertEqual([li["track_metadata"]["track_name"] for li in listens], ["l", "a"])
        self.assertEqual(dict(included), {"L": 1, "A": 1})
        self.assertEqual(dict(skipped), {"source_M": 1, "source_B": 1})

    def test_listen_shape_and_provenance(self):
        listens, _, _ = ex.build([row(T, "Song", "Artist", "A", "Album")], version="0.2.0-beta")
        self.assertEqual(listens[0], {
            "listened_at": T,
            "track_metadata": {
                "artist_name": "Artist", "track_name": "Song", "release_name": "Album",
                "additional_info": {"submission_client": "Analyse Your Music", "submission_client_version": "0.2.0-beta",
                                    "original_submission_client": "Apple Music (Play Activity export)",
                                    "aym_source": "A", "music_service": "music.apple.com"},
            },
        })

    def test_empty_album_is_omitted_and_lastfm_has_no_music_service(self):
        listens, _, _ = ex.build([row(T, album="")])
        md = listens[0]["track_metadata"]
        self.assertNotIn("release_name", md)
        self.assertNotIn("music_service", md["additional_info"])
        self.assertNotIn("submission_client_version", md["additional_info"])

    def test_skips_invalid_rows(self):
        rows = [row(T, artist=""), row(T + 1, track="  "), row(1000, "old"), {"uts": "x", "artist": "a", "track": "t", "source": "L"},
                row(T + 2, "dup"), row(T + 2, "dup"), row(T + 3, "x" * 20000)]
        listens, skipped, _ = ex.build(rows)
        self.assertEqual([li["listened_at"] for li in listens], [T + 2])
        self.assertEqual(dict(skipped), {"empty_artist": 1, "empty_track": 1, "before_2002_10": 1, "bad_timestamp": 1,
                                         "duplicate": 1, "too_large": 1})

    def test_local_plays_only_with_option_and_never_estimated(self):
        rows = [row(T, "Real", source="M"), row(T + 1, "Guess", source="M")]
        listens, skipped, _ = ex.build(rows, sources=("L", "A", "M"), estimated={(str(T + 1), "guess")})
        self.assertEqual([li["track_metadata"]["track_name"] for li in listens], ["Real"])
        self.assertEqual(skipped["local_estimated_time"], 1)
        # 추정 기록 파일이 없으면 M 은 모두 뺀다
        listens, skipped, _ = ex.build(rows, sources=("L", "A", "M"), estimated=None)
        self.assertEqual(listens, [])
        self.assertEqual(skipped["local_estimated_time"], 2)

    def test_range_is_half_open_and_out_of_range_not_reported(self):
        rows = [row(T - 1, "before", source="M"), row(T, "in"), row(T + 10, "end")]
        listens, skipped, _ = ex.build(rows, start_uts=T, end_uts=T + 10)
        self.assertEqual([li["track_metadata"]["track_name"] for li in listens], ["in"])
        self.assertEqual(dict(skipped), {})

    def test_skips_listens_already_on_listenbrainz_even_with_other_spelling(self):
        rows = [row(T, "Maiden's Cafe"), row(T + 1, "new"), row(T + 2, "Other Song")]
        on_lb = {(T, "maiden'scafe"), (T + 2, "different")}
        listens, skipped, _ = ex.build(rows, on_listenbrainz=on_lb)
        self.assertEqual([li["listened_at"] for li in listens], [T + 1, T + 2])
        self.assertEqual(skipped["already_on_listenbrainz"], 1)

    def test_listenbrainz_keys_reads_all_listens(self):
        class Resp:
            def __init__(self, data):
                self.data, self.status_code, self.headers = data, 200, {}

            def json(self):
                return self.data

        listens = [{"listened_at": T + i, "recording_msid": f"m{i}", "track_metadata": {"artist_name": "a", "track_name": f"Song {i}"}}
                   for i in range(3)]

        def get(url, params=None, headers=None, timeout=None):
            if url.endswith("/validate-token"):
                return Resp({"valid": True, "user_name": "me"})
            rows = sorted((li for li in listens if li["listened_at"] < params["max_ts"]), key=lambda li: -li["listened_at"])
            return Resp({"payload": {"listens": rows[:2]}})

        keys, user = ex.listenbrainz_keys(token="tok", get=get, sleep=lambda s: None, now=lambda: T + 100)
        self.assertEqual(user, "me")
        self.assertEqual(keys, {(T, "song0"), (T + 1, "song1"), (T + 2, "song2")})

    def test_listenbrainz_rows_included_unless_already_there(self):
        rows = [row(T, "b-old", source="B"), row(T + 1, "b-new", source="B")]
        listens, skipped, included = ex.build(rows, sources=("L", "A", "B"), on_listenbrainz={(T, "b-old")})
        self.assertEqual([li["track_metadata"]["track_name"] for li in listens], ["b-new"])
        self.assertEqual(listens[0]["track_metadata"]["additional_info"]["original_submission_client"], "ListenBrainz")
        self.assertEqual(skipped["already_on_listenbrainz"], 1)

    def test_sorted_oldest_first(self):
        listens, _, _ = ex.build([row(T + 5, "b"), row(T, "a")])
        self.assertEqual([li["listened_at"] for li in listens], [T, T + 5])

    def test_kst_day(self):
        self.assertEqual(ex._kst_day("2026-01-01"), 1767193200)      # 2025-12-31 15:00 UTC


class ZipTest(unittest.TestCase):
    def test_zip_contains_one_json_per_line(self):
        listens, _, _ = ex.build([row(T, "한글 곡", "アーティスト"), row(T + 1, "b")])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "out.zip"
            ex.write_zip(listens, path)
            with zipfile.ZipFile(path) as zf:
                self.assertEqual(zf.namelist(), ["listens.jsonl"])
                lines = zf.read("listens.jsonl").decode("utf-8").splitlines()
            self.assertEqual([json.loads(x) for x in lines], listens)
            self.assertIn("한글 곡", lines[0])                    # ensure_ascii=False
            self.assertFalse(path.with_name("out.zip.tmp").exists())


if __name__ == "__main__":
    unittest.main()

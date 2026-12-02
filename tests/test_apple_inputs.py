"""Apple 입력 파일 일반화 (handoff 작업 4): 라이브러리 XML 을 이름이 달라도(영어·일본어 macOS 등) 찾고, 재생 로그 CSV 에
필수 열이 없으면 조용히 0건으로 넘기지 않고 어떤 열이 없는지 알려 주며 멈춘다. 합성 파일만 쓴다(실제 Apple 파일은 저장소에 없다). 실행:
    python3 -m unittest discover -s tests -v
"""

import csv
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import seoul_tz  # noqa: E402,F401

from app import apple_files, apple_inputs, env_config  # noqa: E402
import detect_fake_scrobbles as det  # noqa: E402
import build_apple_sessions as bas  # noqa: E402

PLAY_COLUMNS = ["Event Type", "Song Name", "Album Name", "Container Album Name", "Event Start Timestamp", "Event End Timestamp",
                "Play Duration Milliseconds", "Media Duration In Milliseconds", "Start Position In Milliseconds", "End Position In Milliseconds"]


def write_library_xml(path: Path, tracks: int = 2):
    data = {"Major Version": 1, "Tracks": {str(i): {"Track ID": i, "Name": f"Song {i}", "Artist": "Ar", "Total Time": 200000} for i in range(tracks)},
            "Playlists": []}
    path.write_bytes(plistlib.dumps(data))


def write_play_csv(path: Path, columns=PLAY_COLUMNS, rows=1):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(columns)
        for i in range(rows):
            values = {"Event Type": "PLAY_START", "Song Name": f"Song {i}", "Album Name": "Al", "Container Album Name": "Al",
                      "Event Start Timestamp": "2026-05-01T03:00:00Z", "Event End Timestamp": "2026-05-01T03:03:00Z",
                      "Play Duration Milliseconds": 180000, "Media Duration In Milliseconds": 180000,
                      "Start Position In Milliseconds": 0, "End Position In Milliseconds": 180000}
            w.writerow([values.get(c, "") for c in columns])


class LibraryXmlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_known_names_in_any_macos_language_are_found(self):
        for name in ("전체.xml", "Library.xml", "ライブラリ.xml", "iTunes Music Library.xml", "라이브러리.xml"):
            with self.subTest(name=name):
                folder = self.dir / name.replace(".", "_")
                folder.mkdir()
                write_library_xml(folder / name)
                self.assertEqual(apple_inputs.find_library_xml(folder).name, name)

    def test_unknown_name_is_found_by_looking_inside_for_the_tracks_key(self):
        write_library_xml(self.dir / "내 보관함 2026.xml", tracks=5)
        (self.dir / "other.xml").write_text("<?xml version='1.0'?><root><note>not a library</note></root>", encoding="utf-8")
        (self.dir / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(apple_inputs.find_library_xml(self.dir).name, "내 보관함 2026.xml")

    def test_the_full_library_wins_over_a_smaller_playlist_export(self):
        write_library_xml(self.dir / "mine.xml", tracks=50)
        write_library_xml(self.dir / "플레이리스트.xml", tracks=2)           # 플레이리스트 내보내기도 Tracks 키가 있다
        self.assertEqual(apple_inputs.find_library_xml(self.dir).name, "mine.xml")

    def test_not_found_returns_none_and_explains(self):
        (self.dir / "other.xml").write_text("<?xml version='1.0'?><root/>", encoding="utf-8")
        self.assertIsNone(apple_inputs.find_library_xml(self.dir))
        self.assertIsNone(apple_inputs.find_library_xml(self.dir / "missing"))
        self.assertIn(".xml", apple_inputs.LIBRARY_XML_HELP)

    def test_checklist_and_env_status_use_the_same_finder(self):
        write_library_xml(self.dir / "Library.xml")
        write_play_csv(self.dir / "Apple Music Play Activity.csv")
        rows = {f["key"]: f for f in apple_files.checklist(str(self.dir))["files"]}
        self.assertEqual(rows["library_xml"]["found"], "Library.xml")
        self.assertTrue(env_config._apple_files_in(self.dir)["library_xml"])
        self.assertEqual(env_config.resolve_apple_dir(str(self.dir)), self.dir)

    def test_checklist_says_why_the_xml_was_not_found(self):
        write_play_csv(self.dir / "Apple Music Play Activity.csv")
        rows = {f["key"]: f for f in apple_files.checklist(str(self.dir))["files"]}
        self.assertIsNone(rows["library_xml"]["found"])
        self.assertIn("찾지 못", rows["library_xml"]["problem"])
        self.assertIsNone(rows["play_activity"]["problem"])


class PlayActivityColumnsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.csv = Path(self.tmp.name) / "Apple Music Play Activity.csv"

    def test_missing_columns_are_named(self):
        cols = [c for c in PLAY_COLUMNS if c not in ("Song Name", "Play Duration Milliseconds")]
        write_play_csv(self.csv, cols)
        self.assertEqual(apple_inputs.missing_columns(self.csv, apple_inputs.PLAY_ACTIVITY_REQUIRED), ["Song Name", "Play Duration Milliseconds"])

    def test_complete_file_has_nothing_missing_even_with_a_bom(self):
        write_play_csv(self.csv)
        self.csv.write_bytes(b"\xef\xbb\xbf" + self.csv.read_bytes())
        self.assertEqual(apple_inputs.missing_columns(self.csv, apple_inputs.PLAY_ACTIVITY_REQUIRED), [])

    def test_load_apple_activity_stops_instead_of_silently_counting_zero(self):
        write_play_csv(self.csv, [c for c in PLAY_COLUMNS if c != "Event Type"])
        with self.assertRaises(SystemExit) as ctx:
            det.load_apple_activity(str(self.csv), {"Song 0"})
        self.assertIn("Event Type", str(ctx.exception))
        self.assertIn("Apple Music Play Activity.csv", str(ctx.exception))

    def test_load_apple_activity_still_works_with_all_columns(self):
        write_play_csv(self.csv)
        counts, _durations, end = det.load_apple_activity(str(self.csv), {"Song 0"})
        self.assertEqual(counts[("Song 0", "2026-05-01")], 1)
        self.assertIsNotNone(end)

    def test_session_builder_names_the_missing_column_instead_of_a_keyerror(self):
        write_play_csv(self.csv, [c for c in PLAY_COLUMNS if c != "Start Position In Milliseconds"])
        with self.assertRaises(SystemExit) as ctx:
            bas.load_play_end_segments(str(self.csv))
        self.assertIn("Start Position In Milliseconds", str(ctx.exception))

    def test_checklist_flags_a_play_log_with_missing_columns(self):
        d = self.csv.parent
        write_play_csv(self.csv, [c for c in PLAY_COLUMNS if c != "Media Duration In Milliseconds"])
        rows = {f["key"]: f for f in apple_files.checklist(str(d))["files"]}
        self.assertIn("Media Duration In Milliseconds", rows["play_activity"]["problem"])
        self.assertEqual(rows["play_activity"]["found"], "Apple Music Play Activity.csv")


class ScriptsUseTheFinderTest(unittest.TestCase):
    def test_fill_local_plays_finds_a_non_korean_library_name_in_the_apple_folder(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            apple = root / "apple"
            apple.mkdir()
            write_library_xml(apple / "Library.xml")
            (root / "me_scrobbles.csv").write_text("uts,utc_time,artist,album,track,source\n", encoding="utf-8")
            env = {**os.environ, "AYM_RULES_DIR": str(root / "rules")}
            out = subprocess.run([sys.executable, str(ROOT / "scripts" / "fill_local_plays.py"), "--data-dir", str(root), "--apple-dir", str(apple)],
                                 capture_output=True, text=True, timeout=60, env=env, cwd=ROOT)
            self.assertNotIn("가 없습니다", out.stdout + out.stderr)          # "전체.xml 이 없다"며 죽지 않는다
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()

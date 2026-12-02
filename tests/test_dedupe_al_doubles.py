"""dedupe_al_doubles.plan 테스트 (합성 데이터). 실행:
    python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import seoul_tz  # noqa: E402,F401  (서울 기준 기대값이라 시간대를 고정한다)

import dedupe_al_doubles as dd  # noqa: E402
import detect_fake_scrobbles as det  # noqa: E402

KST = timezone(timedelta(hours=9))
DAY = int(datetime(2026, 5, 1, 12, 0, tzinfo=KST).timestamp())      # 2026-05-01 12:00 KST
LOG_END = DAY + 10 * 86400


def row(u, track, source, artist="Ar"):
    return {"uts": str(u), "utc_time": "", "artist": artist, "album": "Al", "track": track, "source": source}


def sess(u, track, play_s=200):
    return {"uts": u, "track": track, "album": "Al", "play_s": play_s, "media_s": play_s}


def catalog(*tracks):
    return det.CatalogIndex([{"Title": t, "Artist": "Ar", "Apple Music Track Identifier": "1"} for t in tracks])


class PlanTest(unittest.TestCase):
    def run_plan(self, rows, sessions, cat=None, alias=None):
        apple = dd.AppleSessions(sessions, alias or {})
        return dd.plan(rows, apple, cat or catalog("Song", "Other", "Yuri", "유리"), LOG_END)

    def test_double_recorded_play_removes_the_lastfm_row(self):
        rows = [row(DAY, "Song", "A"), row(DAY + 400, "Song", "L")]           # Apple 은 1번 재생
        remove, hold, stats = self.run_plan(rows, [sess(DAY, "Song")])
        self.assertEqual([i for i, _ in remove], [1])
        self.assertEqual(remove[0][1]["reason"], "near_apple_play")
        self.assertEqual(hold, [])

    def test_real_repeat_confirmed_by_apple_is_kept(self):
        rows = [row(DAY, "Song", "A"), row(DAY + 400, "Song", "L")]
        remove, _, stats = self.run_plan(rows, [sess(DAY, "Song"), sess(DAY + 400, "Song")])
        self.assertEqual(remove, [])
        self.assertEqual(stats["groups_with_excess"], 0)

    def test_removes_at_most_the_excess_preferring_contradicted_rows(self):
        rows = [row(DAY, "Song", "A"), row(DAY + 300, "Song", "L"), row(DAY + 1000, "Song", "L"), row(DAY + 1500, "Song", "L")]
        # Apple: Song 2회 (DAY, DAY+1500) + DAY+1000 에는 다른 곡 재생 중
        sessions = [sess(DAY, "Song"), sess(DAY + 1500, "Song"), sess(DAY + 900, "Other", 300)]
        remove, _, stats = self.run_plan(rows, sessions)
        self.assertEqual(stats["excess_plays"], 2)
        self.assertEqual([i for i, _ in remove], [2, 1])                      # 모순(다른 곡 재생 중) 먼저, 그다음 A 와 가까운 순
        self.assertEqual(remove[0][1]["reason"], "apple_playing_other_song")

    def test_lastfm_row_far_from_any_apple_activity_is_held(self):
        rows = [row(DAY, "Song", "A"), row(DAY + 4 * 3600, "Song", "L")]
        remove, hold, stats = self.run_plan(rows, [sess(DAY, "Song")])
        self.assertEqual(remove, [])
        self.assertEqual([i for i, _ in hold], [1])
        self.assertEqual(stats["excess_left_unremoved"], 1)

    def test_renamed_title_counts_apple_sessions_under_old_name(self):
        rows = [row(DAY, "유리", "A"), row(DAY + 300, "유리", "L")]
        alias = dd.title_aliases([{"field": "track", "old_title": "Yuri", "new_title": "유리"}])
        remove, _, _ = self.run_plan(rows, [sess(DAY, "Yuri"), sess(DAY + 300, "Yuri")], alias=alias)
        self.assertEqual(remove, [])                                            # Apple 은 2번 재생 (옛 이름으로 기록)

    def test_only_days_with_both_a_and_l(self):
        rows = [row(DAY, "Song", "L"), row(DAY + 400, "Song", "L")]
        remove, _, _ = self.run_plan(rows, [sess(DAY, "Song")])
        self.assertEqual(remove, [])                                            # L 만 있는 날은 이 규칙 밖

    def test_noncatalog_or_unknown_tracks_are_skipped(self):
        rows = [row(DAY, "Mine", "A"), row(DAY + 300, "Mine", "L")]
        nc = det.CatalogIndex([{"Title": "Mine", "Artist": "Ar", "Apple Music Track Identifier": ""}])
        self.assertEqual(self.run_plan(rows, [sess(DAY, "Mine")], cat=nc)[0], [])
        self.assertEqual(self.run_plan(rows, [sess(DAY, "Mine")], cat=catalog("Else"))[0], [])

    def test_last_log_day_is_not_judged(self):
        end = DAY + 3600
        rows = [row(DAY, "Song", "A"), row(DAY + 400, "Song", "L")]
        apple = dd.AppleSessions([sess(DAY, "Song")], {})
        self.assertEqual(dd.plan(rows, apple, catalog("Song"), end)[0], [])

    def test_listenbrainz_rows_count_as_baseline(self):
        rows = [row(DAY, "Song", "A"), row(DAY + 400, "Song", "B")]
        remove, _, _ = self.run_plan(rows, [sess(DAY, "Song")])
        self.assertEqual([i for i, _ in remove], [1])

    def test_lastfm_row_that_is_the_only_record_of_an_apple_session_is_kept(self):
        """Apple 2회(01:00 = A 행, 13:10 = L 로만 기록). L 은 13:07·13:13 두 개 → 13:10 세션과 가까운 L 을 남기고 다른 하나를 지운다."""
        base = DAY - 11 * 3600                                                 # 같은 날 01:00 KST
        rows = [row(base, "Song", "A"), row(base + 12 * 3600 + 420, "Song", "L"), row(base + 12 * 3600 + 780, "Song", "L")]
        sessions = [sess(base, "Song"), sess(base + 12 * 3600 + 770, "Song")]
        remove, _, stats = self.run_plan(rows, sessions)
        self.assertEqual(stats["excess_plays"], 1)
        self.assertEqual([i for i, _ in remove], [1])                          # 13:13(세션 13:12:50 과 짝)은 남고 13:07 을 지운다


class StateTest(unittest.TestCase):
    """새로고침마다 큰 Apple 로그를 다시 읽지 않도록, 바뀐 것이 없으면 건너뛰는 판단."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.apple = Path(self.tmp.name) / "apple"
        self.data.mkdir()
        self.apple.mkdir()
        (self.apple / "Apple Music Play Activity.csv").write_text("x\n", encoding="utf-8")
        self.rows = [row(DAY, "Song", "A"), row(DAY + 400, "Song", "L"), row(LOG_END + 86400, "New", "B")]

    def tearDown(self):
        self.tmp.cleanup()

    def test_up_to_date_until_rows_in_range_or_apple_export_change(self):
        self.assertFalse(dd.up_to_date(self.data, self.apple, self.rows))          # 상태 파일 없음
        dd.save_state(self.data, self.apple, self.rows, LOG_END)
        self.assertTrue(dd.up_to_date(self.data, self.apple, self.rows))
        later = self.rows + [row(LOG_END + 2 * 86400, "Newer", "B")]              # 로그가 끝난 뒤의 새 기록은 판정 범위 밖
        self.assertTrue(dd.up_to_date(self.data, self.apple, later))
        changed = self.rows + [row(DAY + 900, "Song", "L")]                       # 범위 안의 기록이 늘면 다시 판정
        self.assertFalse(dd.up_to_date(self.data, self.apple, changed))
        import os
        st = (self.apple / "Apple Music Play Activity.csv").stat()
        os.utime(self.apple / "Apple Music Play Activity.csv", ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.assertFalse(dd.up_to_date(self.data, self.apple, self.rows))          # 새 Apple 내보내기

    def test_pending_removals_without_apple_data_is_unknown(self):
        self.assertIsNone(dd.pending_removals(self.data, None, self.rows))
        self.assertIsNone(dd.pending_removals(self.data, Path(self.tmp.name) / "nope", self.rows))

    def test_pending_removals_is_zero_when_up_to_date(self):
        dd.save_state(self.data, self.apple, self.rows, LOG_END)
        self.assertEqual(dd.pending_removals(self.data, self.apple, self.rows), 0)


if __name__ == "__main__":
    unittest.main()

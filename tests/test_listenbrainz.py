"""fetch_listenbrainz.run 과 "기준 기록(L·B)" 처리 테스트 (합성 데이터 + 가짜 ListenBrainz 응답, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fetch_listenbrainz as lb  # noqa: E402
import normalize_artists as na  # noqa: E402
import normalize_titles as nt  # noqa: E402
import sources  # noqa: E402

NOW = 2_000_000_000
DAY = 86400


class Resp:
    def __init__(self, data, status=200, headers=None):
        self.data, self.status_code, self.headers = data, status, headers or {}

    def json(self):
        return self.data


def listen(ts, track, artist="Ar", album="Al", msid=None):
    return {"listened_at": ts, "recording_msid": msid or f"msid-{track}-{ts}",
            "track_metadata": {"artist_name": artist, "release_name": album, "track_name": track}}


class FakeLB:
    """listens: 청취 목록. max_ts 미만을 최신순으로 page_size 씩 준다. fail: 차례로 돌려줄 응답/예외."""

    def __init__(self, listens, page_size=2, user="me", fail=None):
        self.listens, self.page_size, self.user, self.fail = listens, page_size, user, list(fail or [])
        self.calls = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {}), dict(headers or {})))
        if self.fail:
            item = self.fail.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if url.endswith("/validate-token"):
            return Resp({"valid": True, "user_name": self.user})
        rows = sorted((li for li in self.listens if li["listened_at"] < params["max_ts"]), key=lambda li: -li["listened_at"])
        return Resp({"payload": {"count": min(len(rows), self.page_size), "listens": rows[: self.page_size]}})


def write_csv(path, rows, header=("uts", "utc_time", "artist", "album", "track", "source")):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(header))
        w.writeheader()
        for r in rows:
            w.writerow({h: r.get(h, "") for h in header})


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def row(uts, track="T", artist="Ar", source="L"):
    return {"uts": str(uts), "utc_time": "", "artist": artist, "album": "Al", "track": track, "source": source}


class FetchListenBrainzTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.csv = self.dir / "me_scrobbles.csv"
        self.sleeps = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_fetch(self, fake, **kw):
        kw.setdefault("token", "tok")
        return lb.run(self.csv, get=fake, sleep=self.sleeps.append, now=lambda: NOW, **kw)

    def test_adds_new_listens_as_source_b_after_last_lastfm_row(self):
        base = NOW - 30 * DAY
        write_csv(self.csv, [row(base, "old")])
        fake = FakeLB([listen(base + 10, "n1"), listen(base + 20, "n2"), listen(base + 30, "n3")])
        result = self.run_fetch(fake)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["user"], "me")
        self.assertEqual(result["added"], 3)
        rows = read_rows(self.csv)
        self.assertEqual([r["track"] for r in rows], ["n3", "n2", "n1", "old"])
        self.assertEqual({r["source"] for r in rows[:3]}, {"B"})
        self.assertEqual(fake.calls[1][2], {"Authorization": "Token tok", "User-Agent": lb.USER_AGENT})
        self.assertTrue(result["backup"].startswith("me_scrobbles.csv.bak_listenbrainz_"))

    def test_overlap_rescans_and_skips_what_is_already_there(self):
        base = NOW - 5 * DAY
        write_csv(self.csv, [row(base + 100, "b1", source="B"), row(base, "l1")])
        # 마지막 B 이전의 늦게 도착한 청취(base+50)는 겹쳐 훑기로 잡히고, 이미 있는 b1 은 다시 넣지 않는다
        fake = FakeLB([listen(base + 50, "late"), listen(base + 100, "b1"), listen(base + 200, "new")])
        result = self.run_fetch(fake)
        self.assertEqual(result["start_uts"], base + 100 - 14 * DAY)
        self.assertEqual(result["added"], 2)
        self.assertEqual(sorted(r["track"] for r in read_rows(self.csv)), ["b1", "l1", "late", "new"])

    def test_same_play_already_recorded_by_lastfm_with_other_spelling_is_skipped(self):
        base = NOW - 2 * DAY
        write_csv(self.csv, [row(base, "Shine On You Crazy Diamond", artist="Pink Floyd")])
        fake = FakeLB([listen(base, "Shine on you crazy  diamond", artist="pink floyd")])
        result = self.run_fetch(fake)
        self.assertEqual(result["added"], 0)
        self.assertEqual(result["skipped_known"], 1)

    def test_ledger_prevents_readding_renamed_or_deleted_rows(self):
        base = NOW - 2 * DAY
        write_csv(self.csv, [row(base - 100, "x")])
        fake = FakeLB([listen(base, "Orig")])
        self.assertEqual(self.run_fetch(fake)["added"], 1)
        # 사용자가 그 행을 지움 (예: 정리) → 다시 받아도 되살아나지 않는다
        write_csv(self.csv, [row(base - 100, "x")])
        again = self.run_fetch(FakeLB([listen(base, "Orig")]))
        self.assertTrue(again["ok"])
        self.assertEqual(again["added"], 0)
        self.assertEqual([r["track"] for r in read_rows(self.csv)], ["x"])

    def test_preprocess_removed_rows_are_not_readded(self):
        base = NOW - 2 * DAY
        write_csv(self.csv, [row(base - 100, "x")])
        write_csv(self.dir / "preprocess_removed.csv", [row(base, "fake")])
        result = self.run_fetch(FakeLB([listen(base, "fake")]))
        self.assertEqual(result["added"], 0)

    def test_same_second_split_across_pages_is_not_lost(self):
        base = NOW - DAY
        write_csv(self.csv, [row(base - 100, "x")])
        fake = FakeLB([listen(base + 1, "a"), listen(base + 2, "b"), listen(base + 2, "c"), listen(base + 3, "d")], page_size=2)
        result = self.run_fetch(fake)
        self.assertEqual(sorted(r["track"] for r in read_rows(self.csv)), ["a", "b", "c", "d", "x"])
        self.assertEqual(result["added"], 4)

    def test_failure_leaves_file_untouched(self):
        base = NOW - DAY
        write_csv(self.csv, [row(base - 100, "x")])
        before = self.csv.read_bytes()
        fake = FakeLB([listen(base, "a")], fail=[Resp({"valid": True, "user_name": "me"})] + [requests.ConnectionError("x")] * 5)
        result = self.run_fetch(fake)
        self.assertFalse(result["ok"])
        self.assertIn("연결", result["error"])
        self.assertEqual(self.csv.read_bytes(), before)
        self.assertFalse((self.dir / lb.LEDGER_NAME).exists())

    def test_rate_limit_and_server_errors_are_retried(self):
        base = NOW - DAY
        write_csv(self.csv, [row(base - 100, "x")])
        fake = FakeLB([listen(base, "a")], fail=[Resp({"valid": True, "user_name": "me"}),
                                                 Resp({"error": "slow down"}, 429, {"X-RateLimit-Reset-In": "5"}),
                                                 Resp(None, 503)])
        result = self.run_fetch(fake)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["added"], 1)
        self.assertEqual(self.sleeps, [6, 2])

    def test_bad_token(self):
        result = self.run_fetch(FakeLB([], fail=[Resp({"code": 401, "error": "Invalid token"}, 401)]))
        self.assertFalse(result["ok"])
        self.assertIn("토큰", result["error"])

    def test_username_without_token(self):
        fake = FakeLB([listen(NOW - 10, "a")])
        result = self.run_fetch(fake, token=None, username="someone")
        self.assertTrue(result["ok"])
        self.assertTrue(fake.calls[0][0].endswith("/user/someone/listens"))
        self.assertEqual(fake.calls[0][2], {"User-Agent": lb.USER_AGENT})      # 토큰이 없으면 Authorization 을 보내지 않는다

    def test_no_new_listens_does_not_touch_file(self):
        write_csv(self.csv, [row(NOW - 100, "x")])
        before = self.csv.read_bytes()
        result = self.run_fetch(FakeLB([]))
        self.assertTrue(result["ok"])
        self.assertEqual(self.csv.read_bytes(), before)
        self.assertIsNone(result["backup"])


    def test_scrobbler_durations_go_into_the_duration_cache(self):
        import json
        base = NOW - DAY
        write_csv(self.csv, [row(base - 100, "x")])
        li = listen(base, "Song", artist="Ar")
        li["track_metadata"]["additional_info"] = {"duration_ms": 201500}
        known = listen(base + 300, "Known", artist="Ar")
        known["track_metadata"]["additional_info"] = {"duration_ms": 999000}
        (self.dir / "track_durations.json").write_text(json.dumps({"version": 1, "tracks": {"ar\tknown": {"sec": 120, "src": "apple", "tried": 1}}}))
        result = self.run_fetch(FakeLB([li, known]))
        self.assertEqual(result["durations_saved"], 1)
        tracks = json.loads((self.dir / "track_durations.json").read_text())["tracks"]
        self.assertEqual(tracks["ar\tsong"]["sec"], 202)
        self.assertEqual(tracks["ar\tknown"]["sec"], 120)                    # 이미 아는 길이는 그대로

class BaselineSourceTest(unittest.TestCase):
    """B(ListenBrainz) 행도 L 처럼 기준 기록으로 다룬다."""

    def test_is_baseline(self):
        self.assertTrue(sources.is_baseline("L"))
        self.assertTrue(sources.is_baseline("B"))
        self.assertTrue(sources.is_baseline(""))
        self.assertFalse(sources.is_baseline("A"))
        self.assertFalse(sources.is_baseline("M"))

    def test_artist_spelling_follows_listenbrainz_rows_too(self):
        m, _, skipped = na.build_mapping({"Have A Nice Life": {"A": 400}, "Have a Nice Life": {"B": 5}})
        self.assertEqual(m, {"Have A Nice Life": "Have a Nice Life"})
        self.assertEqual(skipped, [])

    def test_title_spelling_follows_listenbrainz_rows_too(self):
        rows = [{"artist": "X", "track": "Tori no uta", "source": "A"}] * 3 + [{"artist": "X", "track": "Tori no Uta", "source": "B"}]
        m, _, _ = nt.build_title_mapping(rows, "track")
        self.assertEqual(m, {("X", "Tori no uta"): "Tori no Uta"})


if __name__ == "__main__":
    unittest.main()

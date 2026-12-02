"""callData.run 테스트 (합성 데이터 + 가짜 Last.fm 응답, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import csv
import gzip
import sys
import tempfile
import unittest
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import callData as cd  # noqa: E402

NOW = 2_000_000_000


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class FakeLastfm:
    """scrobbles: [(uts, artist, track)]. Last.fm 처럼 최신순으로 page_size 씩 나눠 준다. fail: {page: [응답 또는 예외, ...]} (차례로 소비)."""

    def __init__(self, scrobbles, page_size=2, fail=None, nowplaying=False):
        self.scrobbles, self.page_size, self.fail = scrobbles, page_size, dict(fail or {})
        self.nowplaying, self.calls = nowplaying, []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(dict(params))
        page = params["page"]
        queue = self.fail.get(page)
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        lo, hi = params.get("from", 0), params["to"]
        rows = sorted((s for s in self.scrobbles if lo <= s[0] <= hi), key=lambda s: -s[0])
        pages = max(1, -(-len(rows) // self.page_size)) if rows else 0
        chunk = rows[(page - 1) * self.page_size: page * self.page_size]
        tracks = [{"artist": {"#text": a}, "album": {"#text": "Al"}, "name": t, "date": {"uts": str(u)}} for u, a, t in chunk]
        if self.nowplaying and page == 1:
            tracks.insert(0, {"artist": {"#text": "Now"}, "album": {"#text": ""}, "name": "Playing", "@attr": {"nowplaying": "true"}})
        return Resp({"recenttracks": {"track": tracks, "@attr": {"totalPages": str(pages), "total": str(len(rows))}}})


def write_csv(path, rows, header=("uts", "utc_time", "artist", "album", "track", "source")):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(header))
        w.writeheader()
        for r in rows:
            w.writerow({h: r.get(h, "") for h in header})


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def row(uts, artist="Ar", track="T", source="L", **extra):
    return {"uts": str(uts), "utc_time": "", "artist": artist, "album": "Al", "track": track, "source": source, **extra}


class CallDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.csv = self.dir / "me_scrobbles.csv"
        self.sleeps = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_fetch(self, fake, **kw):
        kw.setdefault("checkpoint_pages", 1)
        return cd.run("me", "key", self.csv, get=fake, sleep=self.sleeps.append, now=lambda: NOW, pause=0, **kw)

    def uts_in_file(self):
        return [int(r["uts"]) for r in read_csv(self.csv)[1]]

    # --- 어디서부터 받나 ---------------------------------------------------

    def test_since_uses_only_lastfm_rows(self):
        write_csv(self.csv, [row(500, source="A"), row(400, source="M"), row(100), row(90)])
        self.assertEqual(cd.last_lastfm_uts(read_csv(self.csv)[1]), 100)
        fake = FakeLastfm([(150, "Ar", "Missed")])
        result = self.run_fetch(fake)
        self.assertEqual(fake.calls[0]["from"], 101)
        self.assertEqual(fake.calls[0]["to"], NOW)
        self.assertTrue(result["ok"])
        self.assertIn(150, self.uts_in_file())

    def test_rows_without_source_count_as_lastfm(self):
        self.assertEqual(cd.last_lastfm_uts([{"uts": "7"}, {"uts": "9", "source": "A"}]), 7)

    def test_no_file_fetches_everything(self):
        fake = FakeLastfm([(10, "A", "x"), (20, "B", "y"), (30, "C", "z")])
        result = self.run_fetch(fake)
        self.assertNotIn("from", fake.calls[0])
        self.assertEqual(result["added"], 3)
        self.assertEqual(self.uts_in_file(), [30, 20, 10])
        self.assertIsNone(result["backup"])

    # --- 실패해도 빠지지 않는다 --------------------------------------------

    def test_failure_mid_way_keeps_older_pages_and_resumes(self):
        write_csv(self.csv, [row(100)])
        scrobbles = [(u, "Ar", f"t{u}") for u in (110, 120, 130, 140, 150, 160)]   # 2개씩 3페이지: p3=110,120 p2=130,140 p1=150,160
        fake = FakeLastfm(scrobbles, fail={2: [Resp({"error": 10, "message": "Invalid API key"}, 403)]})
        result = self.run_fetch(fake)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], 10)
        self.assertIn("API 키", result["error"])
        self.assertTrue(result["saved"])
        # 오래된 페이지만 빈틈 없이 저장. 마지막 초(120)는 같은 초의 행이 더 있을 수 있어 다음 실행으로 미룬다
        self.assertEqual(sorted(self.uts_in_file()), [100, 110])

        again = self.run_fetch(FakeLastfm(scrobbles))
        self.assertTrue(again["ok"])
        self.assertEqual(sorted(self.uts_in_file()), [100, 110, 120, 130, 140, 150, 160])

    def test_old_bug_newest_first_partial_save_does_not_happen(self):
        """예전 코드는 1페이지(최신)만 저장하고 성공으로 끝났다. 이제 최신 페이지만 저장되는 일은 없다."""
        scrobbles = [(u, "Ar", f"t{u}") for u in (10, 20, 30, 40)]     # p1 = 30, 40 (최신) / p2 = 10, 20
        result = self.run_fetch(FakeLastfm(scrobbles, fail={2: [requests.ConnectionError("x")] * 5}))
        self.assertFalse(result["ok"])
        self.assertIn("연결", result["error"])
        self.assertFalse(self.csv.exists())

    def test_transient_errors_are_retried(self):
        scrobbles = [(u, "Ar", f"t{u}") for u in (10, 20, 30, 40)]
        fake = FakeLastfm(scrobbles, fail={2: [Resp({"error": 29, "message": "Rate limit"}), Resp(None, 502),
                                                requests.Timeout("slow")]})
        result = self.run_fetch(fake)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(sorted(self.uts_in_file()), [10, 20, 30, 40])
        self.assertEqual(self.sleeps, [1, 2, 4])

    def test_invalid_json_is_retried_then_fails(self):
        fake = FakeLastfm([(10, "A", "x")], fail={1: [Resp(ValueError("bad json"))] * 10})
        result = self.run_fetch(fake)
        self.assertFalse(result["ok"])
        self.assertFalse(self.csv.exists())

    def test_private_profile_is_an_error_not_no_new_data(self):
        write_csv(self.csv, [row(100)])
        before = self.csv.read_bytes()
        fake = FakeLastfm([], fail={1: [Resp({"error": 17, "message": "Login: User required to be logged in"})]})
        result = self.run_fetch(fake)
        self.assertFalse(result["ok"])
        self.assertIn("비공개", result["error"])
        self.assertEqual(self.csv.read_bytes(), before)
        self.assertEqual(list(self.dir.glob("*.bak_*")), [])

    def test_unknown_user_message(self):
        result = self.run_fetch(FakeLastfm([], fail={1: [Resp({"error": 6, "message": "User not found"}, 404)]}))
        self.assertIn("유저", result["error"])

    def test_pro_required_message(self):
        msg = "Pro Required - The owner of this API key must have an active Pro subscription to call this method"
        result = self.run_fetch(FakeLastfm([], fail={1: [Resp({"error": 33, "message": msg}, 403)]}))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], 33)
        self.assertIn("Pro", result["error"])
        self.assertEqual(self.sleeps, [])                       # 다시 시도하지 않는다

    def test_unexpected_shape_is_an_error(self):
        result = self.run_fetch(FakeLastfm([], fail={1: [Resp({"something": "else"})]}))
        self.assertFalse(result["ok"])

    # --- 같은 초 경계 -------------------------------------------------------

    def test_same_second_split_across_checkpoint_is_not_lost(self):
        # 최신순으로 p1 = (30, d), (20, b) / p2 = (20, c), (10, a): 20초의 두 행이 페이지 경계에서 나뉨
        scrobbles = [(10, "Ar", "a"), (20, "Ar", "b"), (20, "Ar", "c"), (30, "Ar", "d")]
        fake = FakeLastfm(scrobbles)
        saved_after_first_checkpoint = []
        orig_save = cd.write_csv_atomic

        def spy(path, header, rows, bom=True):
            saved_after_first_checkpoint.append(sorted(int(r["uts"]) for r in rows))
            return orig_save(path, header, rows, bom)

        cd.write_csv_atomic = spy
        try:
            result = self.run_fetch(fake)
        finally:
            cd.write_csv_atomic = orig_save
        self.assertTrue(result["ok"])
        self.assertEqual(saved_after_first_checkpoint[0], [10])          # 20초 행은 다음으로 미룸
        self.assertEqual(sorted(self.uts_in_file()), [10, 20, 20, 30])

    # --- 기존 파일 보존 ----------------------------------------------------

    def test_keeps_extra_columns_and_existing_rows_and_backs_up(self):
        write_csv(self.csv, [row(100, note="keep me"), row(50, source="A", note="")],
                  header=("uts", "utc_time", "artist", "album", "track", "source", "note"))
        result = self.run_fetch(FakeLastfm([(120, "New", "n")]))
        header, rows = read_csv(self.csv)
        self.assertEqual(header, ["uts", "utc_time", "artist", "album", "track", "source", "note"])
        self.assertEqual([r["uts"] for r in rows], ["120", "100", "50"])
        self.assertEqual(rows[1]["note"], "keep me")
        self.assertEqual(rows[0]["source"], "L")
        self.assertEqual(rows[0]["utc_time"], "1970-01-01 00:02:00")
        self.assertTrue(result["backup"].startswith("me_scrobbles.csv.bak_fetch_"))
        with gzip.open(self.dir / result["backup"], "rt", encoding="utf-8-sig") as f:
            self.assertEqual(len(list(csv.DictReader(f))), 2)

    def test_does_not_readd_existing_or_preprocess_removed_rows(self):
        write_csv(self.csv, [row(100), row(130, source="A", track="dupA")])
        write_csv(self.dir / "preprocess_removed.csv", [row(120, track="fake")])
        fake = FakeLastfm([(110, "Ar", "real"), (120, "Ar", "fake"), (130, "Ar", "dupA"), (130, "Ar", "other")])
        result = self.run_fetch(fake)
        self.assertEqual(result["added"], 2)
        self.assertEqual(result["skipped_known"], 2)
        tracks = sorted(r["track"] for r in read_csv(self.csv)[1])
        self.assertEqual(tracks, ["T", "dupA", "other", "real"])

    def test_no_new_data_does_not_touch_file(self):
        write_csv(self.csv, [row(100)])
        before = self.csv.read_bytes()
        result = self.run_fetch(FakeLastfm([(100, "Ar", "T")]))
        self.assertTrue(result["ok"])
        self.assertEqual(result["added"], 0)
        self.assertEqual(self.csv.read_bytes(), before)

    def test_nowplaying_is_skipped(self):
        result = self.run_fetch(FakeLastfm([(10, "A", "x")], nowplaying=True))
        self.assertEqual(result["added"], 1)


class ParseTest(unittest.TestCase):
    def test_single_track_object_and_missing_fields(self):
        data = {"recenttracks": {"track": {"name": "Solo", "date": {"uts": "5"}}}}
        self.assertEqual(cd.parse_tracks(data), [{"uts": "5", "utc_time": "1970-01-01 00:00:05", "artist": "", "album": "",
                                                  "track": "Solo", "source": "L"}])


if __name__ == "__main__":
    unittest.main()

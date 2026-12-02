"""csv_backup (gzip 백업 + 종류별 보관 개수 + 정리/복원) 테스트. 임시 폴더의 합성 CSV 만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import gzip
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import csv_backup  # noqa: E402


class CsvBackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.csv = self.dir / "user_scrobbles.csv"
        self.csv.write_text("uts,artist,track\n1,A,x\n2,B,y\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_old(self, kind, stamp, gz=False):
        """과거 시각의 백업을 흉내 낸다."""
        name = f"{self.csv.name}.bak_{kind}_{stamp}" + (".gz" if gz else "")
        p = self.dir / name
        if gz:
            with gzip.open(p, "wb") as f:
                f.write(self.csv.read_bytes())
        else:
            p.write_bytes(self.csv.read_bytes())
        return p

    def test_make_backup_is_gzip_with_same_content(self):
        backup = csv_backup.make_backup(self.csv, "titlenorm")
        self.assertTrue(backup.name.startswith("user_scrobbles.csv.bak_titlenorm_"))
        self.assertEqual(backup.suffix, ".gz")
        self.assertEqual(csv_backup.read_backup(backup), self.csv.read_bytes())

    def test_keeps_only_latest_n_per_kind(self):
        for i in range(7):
            self._fake_old("artistnorm", f"2026010{i + 1}_000000", gz=True)
        other = self._fake_old("titlenorm", "20260101_000000", gz=True)
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "3"}):
            csv_backup.make_backup(self.csv, "artistnorm")
        mine = csv_backup.list_backups(self.csv, "artistnorm")
        self.assertEqual(len(mine), 3)
        self.assertTrue(other.exists())            # 다른 종류는 건드리지 않는다

    def test_make_backup_does_not_delete_legacy_uncompressed(self):
        legacy = [self._fake_old("titlenorm", f"2026010{i}_000000") for i in range(1, 9)]
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "2"}):
            csv_backup.make_backup(self.csv, "titlenorm")
        self.assertTrue(all(p.exists() for p in legacy))

    def test_same_second_backups_do_not_overwrite_each_other(self):
        fixed = mock.Mock()
        fixed.now.return_value = datetime(2026, 12, 3, 12, 0, 0)
        with mock.patch.object(csv_backup, "datetime", fixed):
            first = csv_backup.make_backup(self.csv, "artistnorm")
            self.csv.write_text("second\n", encoding="utf-8")
            second = csv_backup.make_backup(self.csv, "artistnorm")
            third = csv_backup.make_backup(self.csv, "artistnorm")
        self.assertEqual(len({first.name, second.name, third.name}), 3)
        self.assertTrue(second.name.endswith("_20261203_120000_2.gz") and third.name.endswith("_20261203_120000_3.gz"))
        self.assertEqual(csv_backup.read_backup(second), b"second\n")                     # 첫 백업이 두 번째 내용으로 덮이지 않았다
        self.assertEqual([p.name for p in csv_backup.list_backups(self.csv, "artistnorm")], [first.name, second.name, third.name])   # 순서도 맞다

    def test_recent_backups_survive_the_count_limit_but_old_ones_do_not(self):
        now = datetime(2026, 12, 3, 12, 0, 0)
        young = [self._fake_old("artistnorm", f"202611{d:02d}_000000", gz=True) for d in (10, 15, 20)]    # 13~23일 전: 기간 안
        old = [self._fake_old("artistnorm", f"2026100{d}_000000", gz=True) for d in (1, 2)]                  # 60일 전쯤: 기간 밖
        fixed = mock.Mock()
        fixed.now.return_value = now
        fixed.strptime = datetime.strptime
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "2", "BACKUP_KEEP_DAYS": "30"}), mock.patch.object(csv_backup, "datetime", fixed):
            csv_backup.make_backup(self.csv, "artistnorm")
        left = {p.name for p in csv_backup.list_backups(self.csv, "artistnorm")}
        self.assertTrue(all(p.name in left for p in young))            # 개수(2개)를 넘어도 30일 안이라 남는다
        self.assertFalse(any(p.name in left for p in old))             # 개수도 넘고 기간도 넘은 것만 지운다

    def test_keep_days_zero_means_count_only_and_garbage_uses_the_default(self):
        young = [self._fake_old("artistnorm", f"2026113{d}_000000", gz=True) for d in range(0, 4)]
        fixed = mock.Mock()
        fixed.now.return_value = datetime(2026, 12, 3, 12, 0, 0)
        fixed.strptime = datetime.strptime
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "2", "BACKUP_KEEP_DAYS": "0"}), mock.patch.object(csv_backup, "datetime", fixed):
            csv_backup.make_backup(self.csv, "artistnorm")
        self.assertEqual(len(csv_backup.list_backups(self.csv, "artistnorm")), 2)
        with mock.patch.dict(os.environ, {"BACKUP_KEEP_DAYS": "abc"}):
            self.assertEqual(csv_backup.keep_days(), csv_backup.DEFAULT_KEEP_DAYS)
        with mock.patch.dict(os.environ, {"BACKUP_KEEP_DAYS": "-5"}):
            self.assertEqual(csv_backup.keep_days(), 0)
        del young

    def test_keep_count_defaults_and_ignores_garbage(self):
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "abc"}):
            self.assertEqual(csv_backup.keep_count(), csv_backup.DEFAULT_KEEP)
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "0"}):
            self.assertEqual(csv_backup.keep_count(), 1)

    def test_clean_plan_and_apply(self):
        old = [self._fake_old("titlenorm", f"2026010{i}_000000") for i in range(1, 6)]
        with mock.patch.dict(os.environ, {"BACKUP_KEEP": "2"}):
            plan = csv_backup.plan_clean(self.csv)
            self.assertEqual(plan["delete"], old[:3])
            self.assertEqual(plan["compress"], old[3:])
            self.assertTrue(all(p.exists() for p in old))          # 계획만 세웠을 땐 그대로
            csv_backup.apply_clean(plan)
        self.assertFalse(any(p.exists() for p in old))
        left = csv_backup.list_backups(self.csv)
        self.assertEqual(len(left), 2)
        self.assertTrue(all(p.suffix == ".gz" for p in left))
        self.assertEqual(csv_backup.read_backup(left[0]), self.csv.read_bytes())

    def test_restore_returns_old_content_and_saves_current(self):
        backup = csv_backup.make_backup(self.csv, "artistfill")
        original = self.csv.read_bytes()
        self.csv.write_text("uts,artist,track\n9,Z,z\n", encoding="utf-8")
        safety = csv_backup.restore_backup(self.csv, backup)
        self.assertEqual(self.csv.read_bytes(), original)
        self.assertIn("prerestore", safety.name)
        self.assertIn(b"9,Z,z", csv_backup.read_backup(safety))

    def test_restore_from_legacy_uncompressed(self):
        legacy = self._fake_old("preprocess", "20260101_000000")
        self.csv.write_text("changed\n", encoding="utf-8")
        csv_backup.restore_backup(self.csv, legacy)
        self.assertIn(b"1,A,x", self.csv.read_bytes())

    def test_unrelated_files_are_ignored(self):
        (self.dir / "user_scrobbles.csv.bak").write_text("x")
        (self.dir / "other.csv.bak_titlenorm_20260101_000000").write_text("x")
        self.assertEqual(csv_backup.list_backups(self.csv), [])


class ArgvDataDirTest(unittest.TestCase):
    def test_reads_data_dir_from_the_command_line(self):
        from csv_backup import argv_data_dir
        self.assertEqual(argv_data_dir(["--apply", "--data-dir", "/tmp/x", "--json"]), "/tmp/x")
        self.assertEqual(argv_data_dir(["--data-dir=/tmp/y"]), "/tmp/y")
        self.assertIsNone(argv_data_dir(["--apply"]))
        self.assertIsNone(argv_data_dir(["--data-dir"]))                    # 값이 없으면 기본 폴더


if __name__ == "__main__":
    unittest.main()

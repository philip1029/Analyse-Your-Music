"""사용자 규칙 파일 위치(backend/app/rules.py) 테스트. 임시 폴더만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import rules  # noqa: E402


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for target, value in (("LEGACY_DIR", self.root / "config"), ("DEFAULTS_DIR", self.root / "config" / "defaults"), ("DATA_DIR", self.root / "data")):
            p = mock.patch.object(rules, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {}, clear=False)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("AYM_RULES_DIR", None)
        (self.root / "config" / "defaults").mkdir(parents=True)

    def test_default_location_is_data_rules_and_env_overrides_it(self):
        self.assertEqual(rules.path("artist_merge.txt"), self.root / "data" / "rules" / "artist_merge.txt")
        os.environ["AYM_RULES_DIR"] = str(self.root / "elsewhere")
        self.assertEqual(rules.path("artist_merge.txt"), self.root / "elsewhere" / "artist_merge.txt")

    def test_path_and_import_never_create_files(self):
        rules.path("title_merge.txt")
        self.assertFalse((self.root / "data").exists())

    def test_migrate_copies_legacy_rules_then_defaults_and_never_overwrites(self):
        (self.root / "config" / "title_merge.txt").write_text("legacy rule\n", encoding="utf-8")          # 예전 위치의 사용자 규칙
        (self.root / "config" / "defaults" / "title_merge.txt").write_text("# format only\n", encoding="utf-8")
        (self.root / "config" / "defaults" / "recommend.txt").write_text("pool = 12\n", encoding="utf-8")
        created = rules.migrate()
        self.assertEqual(sorted(created), ["recommend.txt", "title_merge.txt"])
        self.assertEqual(rules.path("title_merge.txt").read_text(encoding="utf-8"), "legacy rule\n")       # 옛 규칙이 우선
        self.assertEqual(rules.path("recommend.txt").read_text(encoding="utf-8"), "pool = 12\n")           # 없으면 형식 설명·기본값
        rules.path("title_merge.txt").write_text("my edit\n", encoding="utf-8")
        self.assertEqual(rules.migrate(), [])                                                              # 두 번째는 아무것도 안 한다
        self.assertEqual(rules.path("title_merge.txt").read_text(encoding="utf-8"), "my edit\n")

    def test_migrate_with_nothing_to_copy_creates_nothing(self):
        self.assertEqual(rules.migrate(), [])
        self.assertFalse(rules.rules_dir().exists())

    def test_generated_canonical_moves_to_the_data_folder_once(self):
        (self.root / "config" / "artist_canonical.txt").write_text("a -> b\n", encoding="utf-8")
        self.assertEqual(rules.migrate_generated(self.root / "data"), ["artist_canonical.txt"])
        (self.root / "data" / "artist_canonical.txt").write_text("changed\n", encoding="utf-8")
        self.assertEqual(rules.migrate_generated(self.root / "data"), [])
        self.assertEqual((self.root / "data" / "artist_canonical.txt").read_text(encoding="utf-8"), "changed\n")

    def test_shipped_defaults_contain_no_personal_rules(self):
        """git 에 올라가는 config/defaults 의 개인 규칙 파일은 주석(형식 설명)뿐이어야 한다."""
        real = ROOT / "config" / "defaults"
        for name in ("album_years", "artist_aliases", "artist_keep_separate", "artist_merge", "artist_photo_names", "title_merge"):
            body = [l for l in (real / f"{name}.txt").read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]
            self.assertEqual(body, [], f"{name}.txt 에 규칙 줄이 있어요")
        self.assertEqual(sorted(p.name for p in real.iterdir()), sorted(rules.RULE_FILES))             # 규칙 파일 목록과 배포용 틀이 같다


if __name__ == "__main__":
    unittest.main()

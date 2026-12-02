"""별칭 아티스트 태그 캐시 지우기(scripts/invalidate_alias_cache.py) 테스트. 임시 폴더만 쓰고 네트워크는 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from app import main  # noqa: E402
from app.lastfm import client  # noqa: E402
import invalidate_alias_cache as script  # noqa: E402


class InvalidateAliasCacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cache = root / "artists"
        self.cache.mkdir()
        alias_file = root / "artist_aliases.txt"
        alias_file.write_text("# 합성 별칭\nOld Name -> New Name\nSame -> Same\n", encoding="utf-8")
        for target, value in ((client, "CACHE_DIR"), (client, "ALIAS_FILE")):
            p = mock.patch.object(target, value, self.cache if value == "CACHE_DIR" else alias_file)
            p.start()
            self.addCleanup(p.stop)
        self.old = self.write("Old Name")
        self.new = self.write("New Name")
        self.same = self.write("Same")
        self.other = self.write("Somebody Else")                     # 별칭에 없는 아티스트

    def write(self, artist):
        path = self.cache / f"{client._slugify(artist)}.json"
        path.write_text("[]", encoding="utf-8")
        return path

    def test_dry_run_lists_but_deletes_nothing(self):
        result = script.run(apply=False)
        self.assertEqual((result["applied"], result["count"]), (False, 3))
        self.assertEqual(sorted(result["files"]), sorted(p.name for p in (self.old, self.new, self.same)))
        for path in (self.old, self.new, self.same, self.other):
            self.assertTrue(path.exists())

    def test_apply_deletes_alias_caches_only(self):
        result = script.run(apply=True)
        self.assertEqual(result["count"], 3)                          # 원본·교체 이름이 같은 항목은 한 번만 센다
        for path in (self.old, self.new, self.same):
            self.assertFalse(path.exists())
        self.assertTrue(self.other.exists())
        self.assertEqual(script.run(apply=True)["count"], 0)          # 다시 돌려도 오류 없이 0개

    def test_main_json_last_line_and_default_is_dry_run(self):
        with mock.patch.object(sys, "argv", ["invalidate_alias_cache.py", "--json"]), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(script.main(), 0)
        last = json.loads(printed.call_args.args[0])
        self.assertEqual((last["applied"], last["count"]), (False, 3))
        self.assertTrue(self.old.exists())

    def test_endpoint_is_gone(self):
        self.assertEqual([r for r in main.app.routes if getattr(r, "path", None) == "/api/cache/invalidate-aliases"], [])


if __name__ == "__main__":
    unittest.main()

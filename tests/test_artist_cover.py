"""사진 없는 아티스트의 대체 커버(가장 많이 들은 앨범) 테스트 (임시 .env, 네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import artist_cover, env_config  # noqa: E402


def frame():
    return pd.DataFrame({
        "artist": ["A"] * 6 + ["B"],
        "album": ["Big", "big ", "BIG", "Small", "Small", "", "Other"],
    })


class TopAlbumsTest(unittest.TestCase):
    def test_orders_by_plays_and_merges_case_and_space_variants(self):
        self.assertEqual(artist_cover.top_albums(frame(), "A"), ["Big", "Small"])      # 가장 흔한 표기(Big)로, 빈 앨범은 뺀다

    def test_limit_unknown_artist_and_missing_frame(self):
        self.assertEqual(artist_cover.top_albums(frame(), "A", limit=1), ["Big"])
        self.assertEqual(artist_cover.top_albums(frame(), "Nobody"), [])
        self.assertEqual(artist_cover.top_albums(None, "A"), [])


class SettingTest(unittest.TestCase):
    def test_default_on_and_toggle_via_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            with mock.patch.object(env_config, "ENV_PATH", env), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(env_config.ARTIST_COVER_KEY, None)
                self.assertTrue(env_config.artist_cover_fallback())
                env_config.set_artist_cover_fallback(False)
                self.assertFalse(env_config.artist_cover_fallback())
                env_config.set_artist_cover_fallback(True)
                self.assertTrue(env_config.artist_cover_fallback())
                self.assertNotIn(env_config.ARTIST_COVER_KEY, env.read_text(encoding="utf-8"))


class EndpointTest(unittest.TestCase):
    def run_endpoint(self, enabled, album_cover):
        from app import main
        asked = []

        def fake_album(artist, album, key=None, mb=None):
            asked.append(album)
            return {"url": "cover" if album == album_cover else None, "cached": True}

        with mock.patch.object(main, "get_artist_art", return_value={"url": None, "cached": True}), \
                mock.patch.object(main, "get_album_art", fake_album), \
                mock.patch.object(main, "get_filtered_df", return_value=frame()), \
                mock.patch.object(main.cover_overrides, "get_url", return_value=None), \
                mock.patch.object(main.env_config, "artist_cover_fallback", return_value=enabled):
            return main.artist_art("A"), asked

    def test_uses_the_most_played_album_with_a_cover(self):
        r, asked = self.run_endpoint(True, "Small")
        self.assertEqual((r["url"], r["source"], asked), ("cover", "album", ["Big", "Small"]))

    def test_off_keeps_the_empty_result(self):
        r, asked = self.run_endpoint(False, "Big")
        self.assertEqual((r["url"], asked), (None, []))


if __name__ == "__main__":
    unittest.main()

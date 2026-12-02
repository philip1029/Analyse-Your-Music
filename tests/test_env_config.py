"""env_config (API 키·유저네임·Apple 폴더 설정) 테스트. 임시 폴더와 임시 .env 만 쓴다. 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import env_config  # noqa: E402


class AppleDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._env_path, self._environ = env_config.ENV_PATH, dict(os.environ)
        env_config.ENV_PATH = self.root / ".env"
        os.environ.pop("APPLE_ACTIVITY_DIR", None)

    def tearDown(self):
        env_config.ENV_PATH = self._env_path
        os.environ.clear()
        os.environ.update(self._environ)
        self.tmp.cleanup()

    def make_export(self, *sub):
        folder = self.root.joinpath("export", *sub)
        folder.mkdir(parents=True)
        (folder / "Apple Music Play Activity.csv").write_text("x", encoding="utf-8")
        return folder

    def test_finds_folder_one_level_down_and_saves(self):
        inner = self.make_export("Apple Music Activity")
        status = env_config.save_config(None, None, str(self.root / "export"))
        self.assertEqual(status["apple_dir"], str(inner))
        self.assertTrue(status["apple_files"]["play_activity"])
        self.assertFalse(status["apple_files"]["library_xml"])
        self.assertEqual(os.environ["APPLE_ACTIVITY_DIR"], str(inner))     # 실행 중인 서버와 스크립트에도 바로 적용

    def test_missing_folder_or_no_apple_files_is_rejected_and_nothing_saved(self):
        (self.root / "empty").mkdir()
        for bad in (str(self.root / "nope"), str(self.root / "empty")):
            with self.assertRaises(ValueError):
                env_config.save_config("KEY", "me", bad)
        self.assertFalse(env_config.ENV_PATH.exists())                       # 검증에 실패하면 다른 값도 저장하지 않는다

    def test_none_keeps_and_empty_clears(self):
        folder = self.make_export()
        env_config.save_config("KEY", "me", str(folder))
        self.assertEqual(env_config.save_config(None, None, None)["apple_dir"], str(folder))   # 변경 없음
        cleared = env_config.save_config(None, None, "")
        self.assertEqual(cleared["apple_dir"], "")
        self.assertNotIn("APPLE_ACTIVITY_DIR", os.environ)
        self.assertTrue(cleared["has_api_key"])                                                # 다른 값은 그대로


TOKEN = "11111111-2222-3333-4444-555555555555"      # 합성 값 (실제 토큰 아님)


class FakeResp:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.headers = data, status, {}

    def json(self):
        return self.data


class ListenBrainzConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self._environ = dict(os.environ)
        for key in ("LISTENBRAINZ_TOKEN", "LISTENBRAINZ_USERNAME"):
            os.environ.pop(key, None)
        patcher = mock.patch.object(env_config, "ENV_PATH", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._environ)))

    def test_not_configured_by_default(self):
        status = env_config.get_config_status()
        self.assertFalse(status["has_listenbrainz_token"])
        self.assertEqual(status["listenbrainz_username"], "")
        self.assertFalse(env_config.listenbrainz_configured())

    def test_save_writes_env_and_environ_but_never_returns_the_token(self):
        status = env_config.save_config(None, None, None, TOKEN, "me")
        self.assertIn(TOKEN, self.env.read_text())
        self.assertEqual(os.environ["LISTENBRAINZ_TOKEN"], TOKEN)                 # 실행 중인 서버와 하위 스크립트에도 바로 적용
        self.assertTrue(status["has_listenbrainz_token"])
        self.assertEqual(status["listenbrainz_username"], "me")
        self.assertNotIn(TOKEN, json.dumps(status))                                # 응답 어디에도 토큰이 없다
        self.assertNotIn(TOKEN, json.dumps(env_config.get_config_status()))
        self.assertTrue(env_config.listenbrainz_configured())

    def test_token_only_or_username_only_switches_to_listenbrainz(self):
        env_config.save_config(None, None, None, TOKEN, None)
        self.assertTrue(env_config.listenbrainz_configured())
        env_config.save_config(None, None, None, "", "")
        self.assertFalse(env_config.listenbrainz_configured())
        env_config.save_config(None, None, None, None, "me")
        self.assertTrue(env_config.listenbrainz_configured())

    def test_none_keeps_and_empty_clears_from_env_and_environ(self):
        env_config.save_config("KEY", "lfm", None, TOKEN, "me")
        kept = env_config.save_config(None, None, None, None, None)                # 변경 없음
        self.assertTrue(kept["has_listenbrainz_token"])
        self.assertEqual(kept["listenbrainz_username"], "me")
        cleared = env_config.save_config(None, None, None, "", None)               # 토큰만 지움
        self.assertFalse(cleared["has_listenbrainz_token"])
        self.assertEqual(cleared["listenbrainz_username"], "me")
        self.assertNotIn(TOKEN, self.env.read_text())
        self.assertNotIn("LISTENBRAINZ_TOKEN", os.environ)
        self.assertEqual(env_config.save_config(None, None, None, None, "")["listenbrainz_username"], "")
        self.assertTrue(cleared["has_api_key"])                                    # Last.fm 설정은 그대로
        self.assertEqual(cleared["username"], "lfm")

    def test_clear_while_stale_value_only_in_environ(self):
        os.environ["LISTENBRAINZ_TOKEN"] = TOKEN                                   # 서버 시작 때 .env 에서 올라온 값
        env_config.save_config(None, None, None, "", None)
        self.assertNotIn("LISTENBRAINZ_TOKEN", os.environ)
        self.assertFalse(env_config.listenbrainz_configured())

    def test_values_that_would_break_env_are_rejected_and_nothing_saved(self):
        for token, name in (("a\nLASTFM_API_KEY=x", None), ("a b", None), (None, "me\nX=1"), (TOKEN, "bad\x00name")):
            with self.assertRaises(ValueError) as ctx:
                env_config.save_config("KEY", "lfm", None, token, name)
            self.assertNotIn(TOKEN, str(ctx.exception))                            # 오류 메시지에 입력값을 넣지 않는다
        self.assertFalse(self.env.exists())

    def test_username_may_contain_spaces(self):
        self.assertEqual(env_config.save_config(None, None, None, None, " my name ")["listenbrainz_username"], "my name")


class ValidateListenBrainzTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self._environ = dict(os.environ)
        os.environ.pop("LISTENBRAINZ_TOKEN", None)
        patcher = mock.patch.object(env_config, "ENV_PATH", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._environ)))
        self.calls = []

    def fake_get(self, response):
        def get(url, params=None, headers=None, timeout=None):
            self.calls.append((url, dict(headers or {})))
            if isinstance(response, Exception):
                raise response
            return response
        return get

    def check(self, token, response):
        return env_config.validate_listenbrainz_token(token, get=self.fake_get(response), sleep=lambda s: None)

    def test_valid_token_returns_user_name_only(self):
        result = self.check(TOKEN, FakeResp({"code": 200, "valid": True, "user_name": "me"}))
        self.assertEqual(result, {"valid": True, "user_name": "me"})
        url, headers = self.calls[0]
        self.assertTrue(url.endswith("/validate-token"))
        self.assertEqual(headers["Authorization"], f"Token {TOKEN}")
        self.assertIn("User-Agent", headers)                                       # ListenBrainz 규칙
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_invalid_token_variants(self):
        for response in (FakeResp({"code": 200, "valid": False, "message": "Token invalid."}),
                         FakeResp({"code": 401, "error": "Invalid authorization token."}, status=401)):
            result = self.check(TOKEN, response)
            self.assertFalse(result["valid"])
            self.assertNotIn(TOKEN, json.dumps(result))

    def test_network_error_is_reported_without_the_token(self):
        import requests
        result = self.check(TOKEN, requests.ConnectionError(f"failed for Token {TOKEN}"))     # 예외 문구에 토큰이 있어도 새지 않는다
        self.assertFalse(result["valid"])
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_empty_token_checks_the_saved_one(self):
        self.assertFalse(self.check(None, FakeResp({"valid": True, "user_name": "me"}))["valid"])   # 저장된 것도 없음
        self.assertEqual(self.calls, [])                                           # 요청도 보내지 않는다
        env_config.save_config(None, None, None, TOKEN, None)
        self.assertTrue(self.check("  ", FakeResp({"valid": True, "user_name": "me"}))["valid"])
        self.assertEqual(self.calls[0][1]["Authorization"], f"Token {TOKEN}")

    def test_malformed_token_is_rejected_without_a_request(self):
        self.assertFalse(self.check("a\nb", FakeResp({"valid": True, "user_name": "me"}))["valid"])
        self.assertEqual(self.calls, [])


class ConfigEndpointTest(unittest.TestCase):
    """main 의 엔드포인트 함수를 직접 부른다 (TestClient 에 필요한 httpx 가 없어도 되고, 네트워크도 쓰지 않는다)."""

    def setUp(self):
        from app import main
        self.main = main
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self._environ = dict(os.environ)
        for key in ("LISTENBRAINZ_TOKEN", "LISTENBRAINZ_USERNAME"):
            os.environ.pop(key, None)
        patcher = mock.patch.object(env_config, "ENV_PATH", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._environ)))

    def test_config_roundtrip_hides_token_and_switches_refresh_source(self):
        self.assertFalse(self.main._use_listenbrainz())
        saved = self.main.config_set(self.main.ConfigBody(listenbrainz_token=TOKEN, listenbrainz_username="me"))
        self.assertTrue(saved["has_listenbrainz_token"])
        self.assertNotIn(TOKEN, json.dumps(saved))
        self.assertNotIn(TOKEN, json.dumps(self.main.config_get()))
        self.assertTrue(self.main._use_listenbrainz())                             # 서버를 다시 켜지 않아도 바로 반영
        self.main.config_set(self.main.ConfigBody(listenbrainz_token="", listenbrainz_username=""))
        self.assertFalse(self.main._use_listenbrainz())

    def test_bad_value_returns_error_without_echoing_it(self):
        result = self.main.config_set(self.main.ConfigBody(listenbrainz_token=f"{TOKEN}\nX=1"))
        self.assertIn("error", result)
        self.assertNotIn(TOKEN, json.dumps(result))
        self.assertFalse(self.env.exists())

    def test_validate_endpoint_uses_post_body_and_hides_token(self):
        with mock.patch("requests.get", return_value=FakeResp({"valid": True, "user_name": "me"})) as get:
            result = self.main.listenbrainz_validate(self.main.ListenBrainzTokenBody(token=TOKEN))
        self.assertEqual(result, {"valid": True, "user_name": "me"})
        self.assertNotIn(TOKEN, str(get.call_args.args))                           # 주소에는 토큰이 없다
        self.assertNotIn(TOKEN, str(get.call_args.kwargs.get("params")))


if __name__ == "__main__":
    unittest.main()

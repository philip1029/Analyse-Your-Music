"""사용자 기능이 아닌 엔드포인트 정리(handoff 작업 2)와 쓰기 요청 보호 테스트. 네트워크·git 은 쓰지 않는다. 실행:
    python3 -m unittest discover -s tests -v
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import main  # noqa: E402


class FakeRequest:
    def __init__(self, method, headers):
        self.method, self.headers = method, {k.lower(): v for k, v in headers.items()}


def call_through_middleware(method, **headers):
    """미들웨어를 거쳐 핸들러까지 갔는지(True) 막혔는지(응답 객체)를 돌려준다."""
    reached = []

    async def call_next(_request):
        reached.append(True)
        return "handler-response"

    response = asyncio.run(main._reject_foreign_requests(FakeRequest(method, headers), call_next))
    return response, bool(reached)


def routes_of(path):
    return [r for r in main.app.routes if getattr(r, "path", None) == path]


class RemovedEndpointsTest(unittest.TestCase):
    def test_install_deps_and_debug_endpoints_are_gone(self):
        for path in ("/api/install-deps", "/api/debug/empty-album"):
            self.assertEqual(routes_of(path), [], path)

    def test_deps_install_module_is_gone(self):
        with self.assertRaises(ImportError):
            __import__("app.deps_install")


class UpdateApplyProtectionTest(unittest.TestCase):
    """git pull 을 실행하는 /api/update-apply 는 다른 사이트·낯선 Host 에서 부를 수 없어야 한다 (backend/app/security.py)."""

    def test_only_post_is_registered(self):
        methods = {m for r in routes_of("/api/update-apply") for m in r.methods}
        self.assertEqual(methods, {"POST"})

    def test_cross_site_post_is_blocked_before_the_handler_runs(self):
        for headers in ({"origin": "https://evil.example"}, {"origin": "null"}, {"sec-fetch-site": "cross-site"}):
            with self.subTest(headers=headers), mock.patch.object(main, "apply_update") as apply_update:
                response, reached = call_through_middleware("POST", host="localhost:8000", **headers)
                self.assertFalse(reached)
                self.assertEqual(response.status_code, 403)
                apply_update.assert_not_called()

    def test_foreign_host_is_blocked(self):                  # DNS 리바인딩
        response, reached = call_through_middleware("POST", host="evil.example:8000")
        self.assertFalse(reached)
        self.assertEqual(response.status_code, 400)

    def test_local_screen_reaches_the_handler(self):
        with mock.patch.object(main, "apply_update", return_value={"success": True, "output": "ok"}) as apply_update:
            response, reached = call_through_middleware("POST", host="localhost:8000", origin="http://localhost:5173")
            self.assertTrue(reached)
            self.assertEqual(response, "handler-response")
            self.assertEqual(main.update_apply(), {"success": True, "output": "ok"})
            apply_update.assert_called_once()


if __name__ == "__main__":
    unittest.main()

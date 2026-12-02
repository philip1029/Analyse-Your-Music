"""모든 GET 엔드포인트 스모크 테스트 (handoff 작업 8): 데이터가 없거나, 비었거나, 500행 이상이거나, Apple 기록(A)만 있어도
서버 오류(5xx)·JSON 깨짐(NaN 등) 없이 응답해야 한다. httpx 가 없어도 되도록 ASGI 앱을 직접 불러서, 실제 라우팅과 보안 미들웨어를
거친다. 네트워크는 막고(연결 시도 즉시 실패), 개인 데이터 폴더(data/, backend/cache/)가 바뀌지 않았는지도 확인한다. 실행:
    python3 -m unittest discover -s tests -v
"""

import asyncio
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))
import seoul_tz  # noqa: E402,F401
import tz_harness as h  # noqa: E402

from app import data_file, main  # noqa: E402
from app.analysis import taste  # noqa: E402
from app.lastfm import album_art, client  # noqa: E402

# 응답에 밖으로 나가는 요청이 필요하거나(네트워크), 캐시 파일을 쓰는 엔드포인트: 여기서는 부르지 않는다 (이유를 남긴다)
SKIP = {
    "/api/update-check": "GitHub 에 물어본다 (네트워크)",
    "/api/image-proxy": "외부 이미지를 받아 온다 (네트워크)",
    "/api/album-art": "커버를 찾아 캐시에 쓴다 (네트워크)",
    "/api/artist-art": "사진을 찾아 캐시에 쓴다 (네트워크)",
    "/api/cover-file/{name}": "JSON 이 아니라 이미지 파일 응답",
    "/api/cover-missing": "커버 캐시를 훑는다 (개인 캐시)",
    "/api/taste/artists": "태그 캐시를 읽고 채운다 (네트워크 시도)",
}
# 필수 쿼리 매개변수에 넣을 값 (새 엔드포인트가 필수 매개변수를 늘리면 여기에 추가하라고 테스트가 알려 준다)
REQUIRED = {"name": "Alpha", "date": "2025-03-01", "month": "2025-03", "url": "https://example.com/x.png"}


def asgi_get(path: str, query: str = "") -> tuple[int, bytes]:
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
        "headers": [(b"host", b"localhost:8000")], "client": ("127.0.0.1", 50000), "server": ("localhost", 8000),
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    try:
        asyncio.run(main.app(scope, receive, send))
    except Exception as e:                        # 서버가 처리하지 못한 예외 = 실제 서버에서는 HTTP 500
        return 500, f"{type(e).__name__}: {e}".encode()
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body


def get_routes():
    routes = []
    for route in main.app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        if "GET" in methods and path.startswith("/api/") and getattr(route, "dependant", None):
            required = [p.name for p in route.dependant.query_params if p.field_info.is_required()]
            routes.append((path, required))
    return sorted(routes)


def snapshot(*folders: Path) -> dict:
    out = {}
    for folder in folders:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                st = p.stat()
                out[str(p)] = (st.st_size, st.st_mtime_ns)
    return out


def write_dataset(root: Path, kind: str):
    root.mkdir(parents=True, exist_ok=True)
    if kind == "none":
        return
    lines = [h.HEADER.rstrip("\n")]
    if kind != "empty":
        for uts, utc_time, artist, album, track, source in h.make_rows():
            if kind == "apple_only":
                source = "A"
            lines.append(f"{uts},{utc_time},{artist},{album},{track},{source}")
    (root / "tester_scrobbles.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


class EndpointSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = get_routes()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "artists").mkdir()
        (self.root / "albums").mkdir()
        patches = [
            mock.patch.object(main, "DATA_DIR", self.root),
            mock.patch.object(data_file, "_setting", return_value=None),
            mock.patch.object(main, "lastfm_username", return_value="tester"),
            mock.patch.object(client, "CACHE_DIR", self.root / "artists"),
            mock.patch.object(taste, "CACHE_DIR", self.root / "artists"),
            mock.patch.object(album_art, "CACHE_DIR", self.root / "albums"),
            mock.patch.object(socket.socket, "connect", side_effect=AssertionError("테스트가 네트워크를 쓰려고 했어요")),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        main._base_cache.update(sig=None, df=None)
        main._facts_cache.update(key=None, facts=[])
        self.addCleanup(lambda: main._base_cache.update(sig=None, df=None))

    def sweep(self, kind: str):
        write_dataset(self.root, kind)
        before = snapshot(ROOT / "data", ROOT / "backend" / "cache")
        failures, called = [], 0
        for path, required in self.routes:
            if path in SKIP:
                continue
            unknown = [r for r in required if r not in REQUIRED]
            self.assertEqual(unknown, [], f"{path} 의 필수 매개변수 {unknown} 에 넣을 값을 REQUIRED 에 추가해 주세요")
            query = "&".join(f"{r}={REQUIRED[r]}" for r in required)
            status, body = asgi_get(path, query)
            called += 1
            if status >= 500:
                failures.append(f"{path}?{query} → HTTP {status}: {body[:160]!r}")
                continue
            try:
                json.loads(body)
            except ValueError:
                failures.append(f"{path}?{query} → JSON 이 아님: {body[:120]!r}")
        self.assertEqual(snapshot(ROOT / "data", ROOT / "backend" / "cache"), before, "엔드포인트가 개인 data/ 나 backend/cache/ 를 바꿨어요")
        self.assertGreaterEqual(called, 45)                         # 엔드포인트 목록이 통째로 사라지지 않았는지
        self.assertEqual(failures, [], f"{kind}: 오류 응답 {len(failures)}개\n" + "\n".join(failures))

    def test_no_csv_at_all(self):
        self.sweep("none")

    def test_header_only_csv(self):
        self.sweep("empty")

    def test_about_700_rows(self):
        self.assertGreaterEqual(len(h.make_rows()), 500)
        self.sweep("sample")

    def test_apple_only_no_lastfm_rows(self):
        self.sweep("apple_only")

    def test_ai_prompt_with_a_period_that_has_no_plays_is_a_message_not_a_server_error(self):
        write_dataset(self.root, "sample")
        status, body = asgi_get("/api/ai-prompt", "start=2030-01-01&end=2030-01-31")        # 기록이 없는 기간
        self.assertEqual(status, 200)
        self.assertIn("기록이 없어서", json.loads(body)["error"])
        status, body = asgi_get("/api/ai-prompt/periods", "period=week")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["periods"])                                     # 기록이 있으면 기간 목록이 나온다

    def test_skipped_endpoints_are_still_routes(self):
        paths = {p for p, _ in self.routes}
        self.assertEqual(sorted(set(SKIP) - paths), [], "SKIP 에 있는 엔드포인트가 사라졌어요 (목록을 정리해 주세요)")


if __name__ == "__main__":
    unittest.main()

"""image_proxy.fetch_image 의 재시도 테스트 (네트워크 없음). 실행:
    python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.lastfm import image_proxy as ip  # noqa: E402

URL = "https://lastfm-img.freetls.fastly.net/i/u/300x300/x.jpg"


class Resp:
    def __init__(self, status, body=b"img", ctype="image/jpeg"):
        self.status_code, self.headers, self._body = status, {"content-type": ctype}, body

    def iter_content(self, n):
        yield self._body

    def close(self):
        pass


class FetchImageTest(unittest.TestCase):
    def fetch(self, responses):
        with mock.patch.object(ip.requests, "get", side_effect=responses) as g, mock.patch.object(ip.time, "sleep"):
            return ip.fetch_image(URL), g.call_count

    def test_transient_404_is_retried(self):
        (data, ctype), calls = self.fetch([Resp(404), Resp(200)])
        self.assertEqual((data, ctype, calls), (b"img", "image/jpeg", 2))

    def test_connection_error_is_retried(self):
        (data, _), calls = self.fetch([ip.requests.ConnectionError("x"), Resp(200)])
        self.assertEqual((data, calls), (b"img", 2))

    def test_gives_up_after_the_retries(self):
        with self.assertRaises(ValueError):
            self.fetch([Resp(404)] * 3)

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(ip.requests, "get", return_value=Resp(200, ctype="text/html")) as g:
            with self.assertRaises(ValueError):
                ip.fetch_image(URL)
        self.assertEqual(g.call_count, 1)


if __name__ == "__main__":
    unittest.main()

"""
공유 이미지(canvas)를 만들 때 커버 이미지를 읽기 위한 프록시.
브라우저는 다른 사이트의 이미지를 canvas 에 그린 뒤 PNG 로 저장할 수 없으므로(CORS), 백엔드가 대신 받아서
CORS 가 열린 응답으로 돌려준다. 아무 주소나 받아 주면 내부 서버를 건드릴 수 있어서(SSRF), 앨범 커버(Last.fm,
Cover Art Archive)와 아티스트 사진(Deezer) 호스트만 허용하고 큰 파일·이미지가 아닌 응답은 거부한다.
리다이렉트는 Cover Art Archive 가 실제 파일(archive.org)로 보내는 것 때문에 따라가되, 매 단계 주소를 다시 검사한다.
"""

import time
from urllib.parse import urlparse

import requests

ALLOWED_HOSTS = {"lastfm-img.freetls.fastly.net", "coverartarchive.org", "archive.org"}
ALLOWED_SUFFIXES = (".dzcdn.net", ".archive.org")
MAX_REDIRECTS = 4
MAX_BYTES = 5 * 1024 * 1024
RETRIES = 2                   # 이미지 서버(Last.fm CDN 등)가 잠깐 404·5xx 를 내는 일이 있어서, 그런 응답과 연결 오류는 이만큼 다시 시도한다
RETRY_WAIT = 0.6


def is_allowed(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password:
        return False
    return host in ALLOWED_HOSTS or host.endswith(ALLOWED_SUFFIXES)


def _get(url: str):
    """GET 한 번 (일시적인 404·429·5xx 와 연결 오류는 잠깐 쉬고 다시). 끝내 안 되면 마지막 응답을 돌려주거나 ValueError."""
    last = None
    for attempt in range(RETRIES + 1):
        if attempt:
            time.sleep(RETRY_WAIT)
        try:
            resp = requests.get(url, timeout=10, stream=True, allow_redirects=False)
        except requests.RequestException as e:
            last = e
            continue
        if resp.status_code in (404, 429) or resp.status_code >= 500:
            last = resp
            continue
        return resp
    if isinstance(last, Exception):
        raise ValueError(f"이미지를 받지 못했습니다 ({type(last).__name__}).")
    return last


def fetch_image(url: str) -> tuple[bytes, str]:
    """(이미지 바이트, content-type). 허용되지 않은 주소나 이미지가 아닌 응답이면 ValueError."""
    for _ in range(MAX_REDIRECTS + 1):
        if not is_allowed(url):
            raise ValueError("허용되지 않은 이미지 주소입니다.")
        resp = _get(url)
        if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
            from urllib.parse import urljoin
            url = urljoin(url, resp.headers["location"])
            resp.close()
            continue
        break
    else:
        raise ValueError("리다이렉트가 너무 많습니다.")
    if resp.status_code != 200:
        raise ValueError(f"이미지를 받지 못했습니다 ({resp.status_code}).")
    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    if not ctype.startswith("image/") or ctype == "image/svg+xml":
        raise ValueError("이미지가 아닌 응답입니다.")
    data = b""
    for chunk in resp.iter_content(65536):
        data += chunk
        if len(data) > MAX_BYTES:
            raise ValueError("이미지가 너무 큽니다.")
    return data, ctype

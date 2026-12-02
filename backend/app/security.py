"""
외부에서 이 서버를 부르지 못하게 하는 규칙. 이 앱은 로그인이 없으므로 "누가 부르는가"를 주소로만 가린다.

  - 기본: 이 컴퓨터(localhost, 127.0.0.1, ::1)에서 연 화면만 쓸 수 있다.
  - LAN 모드(start.command 가 기본으로 켠다. 끄려면 ./start.command --local. 환경 변수 AYM_LAN=1): 같은 Wi-Fi 의 사설 IP(10.x, 172.16~31.x, 192.168.x)와 *.local 도 허용.

막는 것
  1. CORS: 다른 웹사이트의 스크립트가 응답(내 청취 기록)을 읽지 못하게, 허용한 출처에만 CORS 헤더를 준다 (예전에는 "*").
  2. 쓰기 요청(POST/PUT/PATCH/DELETE)의 Origin 이 허용한 출처가 아니면 403. CORS 는 "읽기"만 막고, 다른 사이트가 보낸
     본문 없는 POST(예: /api/refresh, /api/update-apply)는 그대로 실행되기 때문이다 (CSRF).
  3. Host 헤더가 허용한 주소가 아니면 400 (DNS 리바인딩: 남의 도메인이 127.0.0.1 을 가리키게 해서 부르는 공격).
  curl·스크립트처럼 Origin 이 없는 요청은 그대로 통과한다 (Host 는 localhost 라 통과).
"""

import ipaddress
import os
import re
from urllib.parse import urlsplit

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}

# CORSMiddleware 에 넘기는 정규식 (전체 일치)
LOCAL_ORIGIN_RE = r"https?://(localhost|127\.0\.0\.1|\[::1\]|[A-Za-z0-9-]+\.localhost)(:\d+)?"
LAN_ORIGIN_RE = (r"https?://(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}"
                 r"|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|[A-Za-z0-9-]+\.local)(:\d+)?")


def lan_mode() -> bool:
    return os.environ.get("AYM_LAN") == "1"


def origin_regex(lan: bool) -> str:
    return f"{LOCAL_ORIGIN_RE}|{LAN_ORIGIN_RE}" if lan else LOCAL_ORIGIN_RE


def host_allowed(hostname: str | None, lan: bool) -> bool:
    name = (hostname or "").strip().lower().strip("[]")
    if not name:
        return False
    if name in _LOCAL_NAMES or name.endswith(".localhost"):
        return True
    if not lan:
        return False
    if name.endswith(".local"):
        return True
    try:
        return ipaddress.ip_address(name).is_private
    except ValueError:
        return False


def _host_of_header(host_header: str) -> str:
    """Host 헤더("localhost:8000", "[::1]:8000")에서 이름만."""
    return urlsplit(f"//{host_header}").hostname or ""


def origin_allowed(origin: str | None, lan: bool) -> bool:
    if not origin:
        return False
    if re.fullmatch(origin_regex(lan), origin) is None:
        return False
    return host_allowed(urlsplit(origin).hostname, lan)


def check_request(method: str, host_header: str | None, origin: str | None, sec_fetch_site: str | None, lan: bool) -> tuple[int, str] | None:
    """막아야 하면 (상태 코드, 이유), 아니면 None."""
    if host_header and not host_allowed(_host_of_header(host_header), lan):
        return 400, "허용되지 않은 주소로 들어온 요청입니다."
    if method.upper() not in SAFE_METHODS:
        if origin is not None and not origin_allowed(origin, lan):
            return 403, "다른 사이트에서 보낸 요청은 받지 않습니다."
        if origin is None and (sec_fetch_site or "").lower() == "cross-site":
            return 403, "다른 사이트에서 보낸 요청은 받지 않습니다."
    return None

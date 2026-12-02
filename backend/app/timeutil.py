"""
시간 계산의 단 하나의 기준. "하루·요일·시간대·월" 같은 달력 계산은 모두 여기서 정한 시간대로 한다.

  - 시간대는 .env(또는 환경 변수)의 TIMEZONE (IANA 이름, 예: Asia/Seoul, America/New_York).
    없으면 이 컴퓨터의 시간대를 쓴다 (TZ 환경 변수 → /etc/localtime → 알 수 없으면 UTC).
  - 이름이 잘못됐으면 TimezoneError (서버는 시작할 때 한 번 확인해서, 오타를 조용히 넘기지 않고 이유를 알린다).
  - 저장하는 시각(uts, utc_time)은 항상 UTC 이고, 여기서는 "보여 줄 때·날짜를 가를 때" 쓰는 시간대만 정한다.
  - 읽은 값은 프로세스 안에서 기억한다. 바꾸려면 .env 를 고치고 서버를 다시 켠다 (reset() 은 테스트용).

표준 라이브러리만 쓴다 (scripts/ 에서도 가볍게 가져다 쓰도록, pandas 는 가져오지 않는다).
"""

import os
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
KOREA = "Asia/Seoul"

_cache: dict = {"name": None}


class TimezoneError(ValueError):
    pass


def _from_env_file() -> str:
    if not ENV_PATH.exists():
        return ""
    try:
        from dotenv import dotenv_values
        return (dotenv_values(ENV_PATH).get("TIMEZONE") or "").strip()
    except Exception:
        return ""


def _system_zone() -> str:
    """이 컴퓨터의 시간대 이름. 알 수 없으면 UTC."""
    name = (os.environ.get("TZ") or "").strip().lstrip(":")
    if name:
        return name
    try:
        target = os.path.realpath("/etc/localtime")
        marker = "zoneinfo" + os.sep
        if marker in target:
            return target.split(marker, 1)[1]
    except OSError:
        pass
    return "UTC"


def _validated(name: str, where: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise TimezoneError(f"{where}의 시간대 '{name}' 를 찾지 못했어요. 'Asia/Seoul', 'America/New_York' 처럼 IANA 이름으로 .env 의 TIMEZONE 에 적어 주세요.")
    return name


def tz_name() -> str:
    """쓰는 시간대의 IANA 이름 (환경 변수 TIMEZONE → .env 의 TIMEZONE → 이 컴퓨터의 시간대)."""
    if _cache["name"] is None:
        configured = (os.environ.get("TIMEZONE") or "").strip() or _from_env_file()
        _cache["name"] = _validated(configured, "TIMEZONE") if configured else _validated(_system_zone(), "이 컴퓨터")
    return _cache["name"]


def reset() -> None:
    """기억한 시간대를 잊는다 (테스트용. 환경 변수·.env 를 바꾼 뒤 다시 읽게 한다)."""
    _cache["name"] = None


def tz() -> tzinfo:
    return ZoneInfo(tz_name())


def plain() -> str:
    """사용자에게 보이는 문구용 시간대 이름: 한국은 "한국 시간", 그 밖에는 "<이름> 시간대"."""
    name = tz_name()
    return "한국 시간" if name == KOREA else f"{name} 시간대"


def describe() -> str:
    """plain() 과 같되 한국은 "한국 시간(KST)"."""
    return "한국 시간(KST)" if tz_name() == KOREA else plain()


def short() -> str:
    """표 머리글 같은 좁은 자리용: 한국은 "KST", 그 밖에는 시간대 이름."""
    name = tz_name()
    return "KST" if name == KOREA else name


def now() -> datetime:
    return datetime.now(tz())


def today() -> date:
    """지금 이 시간대의 오늘 날짜."""
    return now().date()


def from_uts(uts) -> datetime:
    """UNIX 초 → 이 시간대의 시각."""
    return datetime.fromtimestamp(int(uts), tz())


def format_uts(uts, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return from_uts(uts).strftime(fmt)


def day_of(uts) -> str:
    """UNIX 초가 이 시간대에서 어느 날인지 (YYYY-MM-DD)."""
    return format_uts(uts, "%Y-%m-%d")


def day_start_uts(day: str) -> int:
    """이 시간대의 YYYY-MM-DD 00:00:00 의 UNIX 초. 하루 길이가 다른 날(서머타임)도 달력 기준으로 맞게 구한다."""
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=tz()).timestamp())


def day_end_uts(day: str) -> int:
    """이 시간대의 YYYY-MM-DD 마지막 1초(다음 날 00:00 의 1초 전)의 UNIX 초."""
    nxt = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    return day_start_uts(nxt) - 1


def to_local(series):
    """pandas 의 시각 열(UTC 로 읽은 것)을 이 시간대로 바꾼다."""
    return series.dt.tz_convert(tz_name())

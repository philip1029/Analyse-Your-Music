import os
from pathlib import Path

from dotenv import dotenv_values, set_key, unset_key

from app import apple_inputs, timeutil

ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"

# Apple Music 개인정보 내보내기 폴더에서 앱이 읽는 파일 (없어도 앱은 Last.fm 데이터만으로 동작하고, 해당 기능만 건너뛴다)
APPLE_FILES = {
    "play_activity": ["Apple Music Play Activity.csv"],                                    # 가짜/중복 스크로블 판정
    "library_tracks": ["Apple Music Library Tracks.json.zip", "Apple Music Library Tracks.json"],   # 보관함 곡 목록: 정확한 곡 길이
    "daily_tracks": ["Apple Music - Play History Daily Tracks.csv"],                      # 빈 아티스트 채우기
    "library_xml": apple_inputs.LIBRARY_XML_NAMES,                                                            # 음악 앱에서 내보낸 보관함: 곡 길이·아티스트 보강
}


def _apple_files_in(folder: Path) -> dict[str, bool]:
    found = {key: any((folder / name).exists() for name in names) for key, names in APPLE_FILES.items()}
    found["library_xml"] = apple_inputs.find_library_xml(folder) is not None        # 이름이 달라도 Tracks 가 든 .xml 을 찾는다
    return found


def resolve_apple_dir(raw: str) -> Path | None:
    """입력한 경로에서 Apple 내보내기 파일이 있는 폴더를 찾는다. 압축을 푼 맨 위 폴더를 줘도 한두 단계 아래까지 찾아 준다."""
    base = Path(raw.strip()).expanduser()
    if not base.is_dir():
        return None
    folders, level = [base], [base]
    for _ in range(2):                         # 맨 위 폴더 → 한 단계 아래 → 두 단계 아래 순으로 찾는다
        try:
            level = [c for f in level for c in sorted(p for p in f.iterdir() if p.is_dir())]
        except OSError:
            break
        folders += level
    for folder in folders:
        if any(_apple_files_in(folder).values()):
            return folder
    return None


def lastfm_username() -> str | None:
    """Last.fm 유저네임. .env 파일의 LASTFM_USERNAME(옛 이름 USERNAME)만 본다.
    OS 환경 변수 USERNAME(Windows 로그인 이름 등)은 일부러 읽지 않는다 (다른 사람 기록을 받는 사고를 막기 위해)."""
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    name = values.get("LASTFM_USERNAME") or values.get("USERNAME") or os.environ.get("LASTFM_USERNAME") or ""
    return name.strip() or None


def _env_value(key: str) -> str:
    """.env 파일 → OS 환경 변수 순으로 값을 읽는다 (서버를 다시 켜지 않아도 바로 반영되도록 매번 파일을 읽는다)."""
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return (values.get(key) or os.environ.get(key) or "").strip()


ARTIST_COVER_KEY = "ARTIST_ALBUM_COVER_FALLBACK"


def artist_cover_fallback() -> bool:
    """사진이 없는 아티스트에 그 아티스트의 가장 많이 들은 앨범 커버를 대신 쓸지. 기본은 켜짐 (.env 에 0 / false / no / off 를 적으면 꺼짐)."""
    return _env_value(ARTIST_COVER_KEY).lower() not in ("0", "false", "no", "off")


def set_artist_cover_fallback(on: bool) -> None:
    _set_or_clear(ARTIST_COVER_KEY, "" if on else "0")                   # 켜짐이 기본이라 켤 때는 줄을 지운다


def listenbrainz_configured() -> bool:
    """ListenBrainz 토큰이나 유저네임이 있으면 True. 있으면 새로고침이 Last.fm 대신 ListenBrainz 에서 받는다."""
    return any(_env_value(k) for k in ("LISTENBRAINZ_TOKEN", "LISTENBRAINZ_USERNAME"))


def get_config_status() -> dict:
    """
    API 키·토큰 자체는 돌려주지 않고(화면에 평문으로 남기지 않기 위해),
    설정 여부와 유저네임(민감하지 않음)만 반환한다. Apple 폴더는 경로와 찾은 파일을 알려 준다.
    """
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    apple_dir = values.get("APPLE_ACTIVITY_DIR") or ""
    return {
        "has_api_key": bool(values.get("LASTFM_API_KEY")),
        "username": lastfm_username() or "",
        "timezone": timeutil.tz_name(),                      # 날짜·시간대 계산에 쓰는 시간대 (.env 의 TIMEZONE, 없으면 이 컴퓨터의 시간대)
        "has_listenbrainz_token": bool(_env_value("LISTENBRAINZ_TOKEN")),
        "listenbrainz_username": _env_value("LISTENBRAINZ_USERNAME"),
        "apple_dir": apple_dir,
        "artist_cover_fallback": artist_cover_fallback(),
        "apple_files": _apple_files_in(Path(apple_dir)) if apple_dir and Path(apple_dir).is_dir() else {},
    }


def _clean_env_text(value: str, label: str, *, allow_space: bool) -> str:
    """.env 한 줄에 그대로 쓸 수 있는 값인지 확인한다. 줄바꿈·제어문자가 있으면 .env 가 깨지므로 거부한다.
    오류 메시지에는 입력값을 넣지 않는다 (토큰이 로그·화면에 남지 않게)."""
    value = value.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value) or (not allow_space and any(ch.isspace() for ch in value)):
        raise ValueError(f"{label}에 쓸 수 없는 글자(줄바꿈·제어문자{'' if allow_space else '·띄어쓰기'})가 있어요.")
    return value


def _set_or_clear(key: str, value: str) -> None:
    """.env 와 실행 중인 서버(·그 하위 스크립트)의 환경 변수를 같이 바꾼다. 빈 값이면 둘 다에서 지운다."""
    if value:
        set_key(str(ENV_PATH), key, value)
        os.environ[key] = value
    else:
        if ENV_PATH.exists() and key in dotenv_values(ENV_PATH):
            unset_key(str(ENV_PATH), key)
        os.environ.pop(key, None)


def save_config(api_key: str | None, username: str | None, apple_dir: str | None = None,
                listenbrainz_token: str | None = None, listenbrainz_username: str | None = None) -> dict:
    """
    빈 값은 "변경하지 않음"으로 취급한다 (API 키를 화면에 다시 보여주지 않으므로,
    유저네임만 바꾸고 싶을 때 키 입력칸을 비워두면 기존 키가 그대로 유지되어야 함).
    apple_dir, listenbrainz_token, listenbrainz_username 만 예외: None 이면 변경 없음, 빈 문자열이면 설정을 지운다.
    apple_dir 는 값이 있으면 폴더를 확인해서 저장한다 (폴더가 없거나 Apple 파일이 하나도 없으면 ValueError, 아무것도 저장하지 않는다).
    ListenBrainz 값은 .env 한 줄에 쓸 수 없는 글자가 있으면 ValueError (역시 아무것도 저장하지 않는다).
    """
    lb_token = _clean_env_text(listenbrainz_token, "ListenBrainz 토큰", allow_space=False) if listenbrainz_token is not None else None
    lb_username = _clean_env_text(listenbrainz_username, "ListenBrainz 유저네임", allow_space=True) if listenbrainz_username is not None else None

    resolved: Path | None = None
    if apple_dir is not None and apple_dir.strip():
        resolved = resolve_apple_dir(apple_dir)
        if resolved is None:
            names = ", ".join(n for v in APPLE_FILES.values() for n in v)
            raise ValueError(f"Apple Music 폴더를 찾지 못했어요. 폴더가 있는지, 안에 다음 파일 중 하나가 있는지 확인하세요: {names}")

    if not ENV_PATH.exists():
        ENV_PATH.touch()

    if api_key and api_key.strip():
        value = api_key.strip()
        set_key(str(ENV_PATH), "LASTFM_API_KEY", value)
        os.environ["LASTFM_API_KEY"] = value

    if username and username.strip():
        value = username.strip()
        set_key(str(ENV_PATH), "LASTFM_USERNAME", value)
        os.environ["LASTFM_USERNAME"] = value
        if "USERNAME" in dotenv_values(ENV_PATH):
            unset_key(str(ENV_PATH), "USERNAME")          # 옛 이름은 지운다 (OS 의 USERNAME 과 헷갈리지 않게)

    if apple_dir is not None:
        if resolved is not None:
            set_key(str(ENV_PATH), "APPLE_ACTIVITY_DIR", str(resolved))
            os.environ["APPLE_ACTIVITY_DIR"] = str(resolved)
        else:
            unset_key(str(ENV_PATH), "APPLE_ACTIVITY_DIR")
            os.environ.pop("APPLE_ACTIVITY_DIR", None)

    if lb_token is not None:
        _set_or_clear("LISTENBRAINZ_TOKEN", lb_token)
    if lb_username is not None:
        _set_or_clear("LISTENBRAINZ_USERNAME", lb_username)

    return get_config_status()


def validate_listenbrainz_token(token: str | None = None, get=None, sleep=None) -> dict:
    """ListenBrainz 토큰이 맞는지 /1/validate-token 으로 확인한다. token 이 비어 있으면 저장된 토큰을 확인한다.
    돌려주는 값에는 토큰을 넣지 않는다: {"valid": True, "user_name": ...} 또는 {"valid": False, "error": 이유}.
    요청 방식(User-Agent, 속도 제한 헤더, 재시도)은 scripts/fetch_listenbrainz.request_json 을 그대로 쓴다."""
    import sys
    import time

    import requests

    scripts_dir = str(Path(__file__).resolve().parent.parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import fetch_listenbrainz as lb

    try:
        token = _clean_env_text(token, "ListenBrainz 토큰", allow_space=False) if token and token.strip() else _env_value("LISTENBRAINZ_TOKEN")
    except ValueError as e:
        return {"valid": False, "error": str(e)}
    if not token:
        return {"valid": False, "error": "확인할 토큰이 없어요. 토큰을 입력해 주세요."}
    try:
        data = lb.request_json(get or requests.get, f"{lb.API}/validate-token", {}, token, sleep or time.sleep, retries=1)
    except lb.FetchError as e:
        return {"valid": False, "error": str(e)}
    if data.get("valid") and data.get("user_name"):
        return {"valid": True, "user_name": data["user_name"]}
    return {"valid": False, "error": "ListenBrainz 토큰이 올바르지 않아요. listenbrainz.org 설정의 사용자 토큰을 확인해 주세요."}

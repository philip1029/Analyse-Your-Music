import contextlib
import json
import os
import re
import threading
import subprocess
import sys
from pathlib import Path
import pandas as pd
from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app.analysis.ai_prompt import build_ai_prompt
from app.analysis.ai_prompt_period import build_period_prompt, list_periods
from app.analysis.discovery import compute_discovery, get_discovery_timeline
from app.lastfm.album_art import get_album_art
from app.lastfm import cover_overrides
from app.analysis.cover_audit import audit_albums, check_unchecked
from app.lastfm.image_proxy import fetch_image
from app.analysis.report_card import build_report_card
from app.analysis.period_report import build_range_report
from app.analysis.overview_cards import build_overview_cards
from app.lastfm.artist_art import get_artist_art
from app.lastfm.track_preview import get_track_preview
from app.lastfm.durations import norm
from app.analysis.validation import validate_csv
from app.analysis.filters import filter_by_date_range
from app.analysis.keys import unique_artists, unique_count, resolve_all
from app.analysis.library import ranked_page, artist_detail, album_detail, track_detail, durations
from app.analysis.search import search_library
from app.analysis.artist_fill import apply_assignments, missing_groups
from app.analysis import artist_merge, title_merge
from csv_backup import DataLockTimeout, data_lock  # noqa: E402  (artist_merge 가 scripts 폴더를 경로에 넣는다)
from app.analysis.monthly_leaders import monthly_leaders
from app.analysis.listening_time import attach_durations, time_summary, weights
from app.analysis.consistency import compute_consistency, stats_for_keys
from app.analysis.taste import (
    get_artist_tags_page,
    fetch_next_artist_tags,
    compute_tag_comparison,
    compute_tag_distribution,
    compute_tag_evolution,
    compute_tag_evolution_dynamic,
)
from app.analysis.diversity import compute_diversity
from app.version_check import check_for_update, apply_update
from app import apple_files, album_years, album_mbid, album_registry, artist_cover, env_config
from app.musicbrainz import MusicBrainz
from app.refresh_progress import META_STEPS, RefreshProgress
from app.analysis.decades import build_decades, list_albums
from app.analysis.race import build_race
from app.analysis.recommend import build_recommendations
from app.analysis import selection
from app.analysis import favorites
from app.analysis import topster, topster_store
from app.analysis.fun_facts import build_facts
from app.env_config import get_config_status, lastfm_username, listenbrainz_configured, save_config, validate_listenbrainz_token
from app.data_file import DataFileError, find_scrobble_csv
from app import rules, security, timeutil

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")
timeutil.tz()      # .env 의 TIMEZONE 이 잘못됐으면 여기서 이유를 알리고 멈춘다 (오타를 조용히 넘기지 않는다)

@contextlib.asynccontextmanager
async def _lifespan(_app):
    """서버가 켜질 때 한 번: 없는 규칙 파일을 data/rules/ 에 만든다 (옛 config/ 의 파일은 옮기고, 없으면 형식 설명을 복사)."""
    rules.migrate()
    rules.migrate_generated(DATA_DIR)
    yield


app = FastAPI(lifespan=_lifespan)


@app.exception_handler(DataFileError)
def _data_file_error(_request, exc: DataFileError):
    """스크로블 CSV 가 여러 개라 어느 것을 쓸지 모를 때: 조용히 하나를 고르지 않고 이유를 알린다."""
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=409, content={"error": str(exc)})

# 이 컴퓨터(LAN 모드면 같은 Wi-Fi)의 화면만 응답을 읽을 수 있게 한다 (예전에는 "*" 라 아무 웹사이트나 기록을 읽을 수 있었다)
_LAN = security.lan_mode()
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=security.origin_regex(_LAN),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _reject_foreign_requests(request, call_next):
    """다른 사이트가 보낸 쓰기 요청(CSRF)과 낯선 Host(DNS 리바인딩)를 막는다. 규칙은 app/security.py."""
    blocked = security.check_request(request.method, request.headers.get("host"), request.headers.get("origin"),
                                     request.headers.get("sec-fetch-site"), _LAN)
    if blocked:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=blocked[0], content={"error": blocked[1]})
    return await call_next(request)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
_year_lookup = album_years.AlbumYearLookup(DATA_DIR / album_years.CACHE_NAME)


def load_csv_safely(path: Path) -> pd.DataFrame:
    """인코딩 문제(BOM 등)를 고려해서 CSV를 안전하게 읽는다."""
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except UnicodeDecodeError:
        return pd.read_csv(path, encoding="cp949")


_base_cache: dict = {"sig": None, "df": None}
_base_lock = threading.Lock()


def _load_base_df(path: Path) -> pd.DataFrame:
    """
    정리를 마친(빈 값 처리 · 중복 제거) 전체 기록. 페이지 하나가 열리면 API 가 수십 번 불리는데 매번 CSV 를 다시 읽으면
    느려지므로, 파일이 바뀌지 않는 동안(수정 시각·크기가 같은 동안)은 한 번만 읽고 재사용한다.
    호출하는 쪽이 열을 덧붙여도 원본에 영향이 없도록 항상 복사본을 돌려준다.
    """
    st = path.stat()
    sig = (str(path), st.st_mtime_ns, st.st_size)
    with _base_lock:
        if _base_cache["sig"] != sig:
            df = load_csv_safely(path)
            df[["artist", "album", "track"]] = df[["artist", "album", "track"]].fillna("")
            _base_cache["df"] = df.drop_duplicates(subset=["uts", "artist", "track"], keep="first")
            _base_cache["sig"] = sig
        base = _base_cache["df"]
    return base.copy()


def get_filtered_df(start: str | None, end: str | None) -> pd.DataFrame | None:
    """CSV를 읽고 기간 필터까지 적용한 데이터프레임을 반환한다."""
    csv_path = find_scrobble_csv(DATA_DIR)
    if csv_path is None:
        return None
    df = _load_base_df(csv_path)
    # 애플 뮤직 유래(A) 기록 중 라이브러리에서 아티스트/앨범을 못 찾은 일부 곡은
    # artist/album/track이 빈 칸으로 저장되어 있는데, pandas가 이를 NaN(float)으로
    # 읽어들인다. 이 NaN이 그대로 내려가면 문자열 메서드 호출(.lower() 등)에서
    # AttributeError가 나거나 JSON 직렬화 시 "Out of range float values are not
    # JSON compliant: nan" 오류가 난다. 실제 분석/화면용 데이터는 여기서 한 번에
    # 빈 문자열로 정리해서, 이 함수를 쓰는 모든 엔드포인트가 안전하게 문자열로
    # 다룰 수 있게 한다. (원본 결측치 자체를 보고 싶은 /api/validate는
    # get_filtered_df를 쓰지 않고 load_csv_safely를 직접 불러서 원본 NaN을 그대로 본다.)
    df = filter_by_date_range(df, start, end)
    return df


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/update-check")
def update_check():
    return check_for_update()


@app.post("/api/update-apply")
def update_apply():
    return apply_update()


@app.get("/api/config")
def config_get():
    return get_config_status()


class ConfigBody(BaseModel):
    api_key: str | None = None
    username: str | None = None
    apple_dir: str | None = None      # None: 변경 없음 / "": 지움 / 경로: Apple Music 내보내기 폴더
    listenbrainz_token: str | None = None      # None: 변경 없음 / "": 지움 / 값: 저장 (응답에는 다시 나오지 않는다)
    listenbrainz_username: str | None = None   # None: 변경 없음 / "": 지움 / 값: 저장


@app.post("/api/config")
def config_set(body: ConfigBody):
    try:
        return save_config(body.api_key, body.username, body.apple_dir, body.listenbrainz_token, body.listenbrainz_username)
    except ValueError as e:
        return {"error": str(e)}


class ListenBrainzTokenBody(BaseModel):
    token: str | None = None          # 비우면 저장된 토큰을 확인한다


@app.post("/api/listenbrainz/validate")
def listenbrainz_validate(body: ListenBrainzTokenBody):
    """토큰이 맞는지 ListenBrainz 에 물어본다. 토큰이 주소(쿼리)에 남지 않도록 POST 본문으로 받고, 응답에는 토큰을 넣지 않는다."""
    return validate_listenbrainz_token(body.token)


@app.get("/api/apple-files")
def apple_files_status():
    """Apple 폴더 안내: 파일마다 용도·받는 곳·지금 폴더에 있는지."""
    return apple_files.checklist(get_config_status().get("apple_dir"))


class AppleImportBody(BaseModel):
    key: str
    source: str
    overwrite: bool = False


@app.post("/api/apple-files/import")
def apple_files_import(body: AppleImportBody):
    """다른 위치에 받아 둔 Apple 파일을 설정한 Apple 폴더로 복사한다 (원본은 그대로)."""
    folder = get_config_status().get("apple_dir")
    try:
        result = apple_files.import_file(folder, body.source, body.key, body.overwrite)
    except FileExistsError as e:
        return {"error": str(e), "exists": True}
    except ValueError as e:
        return {"error": str(e)}
    return {**result, **apple_files.checklist(folder)}


@app.get("/api/stats")
def stats(start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    if len(df) == 0:
        return {
            "total_scrobbles": 0,
            "unique_tracks": 0,
            "unique_artists": 0,
            "unique_albums": 0,
            "first_scrobble": None,
            "last_scrobble": None,
        }

    return {
        "total_scrobbles": len(df),
        "unique_tracks": unique_count(df, "track"),
        "unique_artists": unique_artists(df),
        "unique_albums": unique_count(df, "album"),
        "first_scrobble": df["utc_time"].min(),
        "last_scrobble": df["utc_time"].max(),
    }


def _grouped(df: pd.DataFrame, by: str, metric: str) -> pd.Series:
    """by 열로 묶은 값: metric == "time" 이면 분(곡 길이 x 재생), 아니면 재생 횟수."""
    if metric == "time":
        return weights(df, "time").groupby(df[by]).sum().round(1)
    return df.groupby(by).size()


@app.get("/api/overview/cards")
def overview_cards(start: str | None = None, end: str | None = None):
    """Overview 통계 카드: 기간 값, 직전 같은 기간(전체 기간이면 최근 30일) 대비 증감, 미니 막대."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return build_overview_cards(df, start, end)


@app.get("/api/time/summary")
def time_summary_endpoint(start: str | None = None, end: str | None = None):
    """총 청취 시간(스크롭 횟수 x 곡 길이), 하루 평균, 가장 많이 들은 날."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return time_summary(df)


@app.get("/api/recommend")
def recommend(salt: int = 0):
    """오늘의 추천 앨범 (다시 들어볼 앨범 / 한 번만 들은 앨범 / 도전). 기간 선택과 상관없이 전체 기록 기준, 날짜와 salt 로 결과가 고정된다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return build_recommendations(df, salt=max(0, salt))


@app.get("/api/overview/decades")
def overview_decades(start: str | None = None, end: str | None = None):
    """Music by decade: 들은 앨범의 발매 연대별 스크로블·앨범·아티스트 수와 연도를 아는 비율(coverage)."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return build_decades(df, _year_lookup)


_facts_cache: dict = {"key": None, "facts": []}


@app.get("/api/overview/facts")
def overview_facts():
    """Overview 의 "Did you know?" 카드 후보 전부 (전체 기록 기준). 어느 것을 보여 줄지는 화면이 랜덤으로 고른다.
    기록 파일이 바뀌거나 날짜가 바뀌기 전에는 다시 계산하지 않는다 (N년 전 오늘 같은 후보가 날짜에 따라 달라진다)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    today = timeutil.today()
    key = (_base_cache["sig"], today.isoformat())
    if _facts_cache["key"] != key:
        _facts_cache.update(key=key, facts=build_facts(df, today))
    return {"facts": _facts_cache["facts"]}


_album_pairs_cache: dict = {"sig": None, "pairs": []}


def _album_pairs_for(df) -> list:
    """(아티스트, 앨범, 재생 수) 목록. 계산이 무거워서 기록 파일이 바뀌기 전에는 다시 계산하지 않는다 (연도 편집 화면이 검색할 때마다 부른다)."""
    sig = _base_cache["sig"]
    if _album_pairs_cache["sig"] != sig:
        _album_pairs_cache.update(sig=sig, pairs=album_years.album_pairs(df))
    return _album_pairs_cache["pairs"]


@app.get("/api/album-years/albums")
def album_years_albums(q: str = "", unknown: bool = False, offset: int = 0, limit: int = 50):
    """연도 편집 화면의 앨범 목록 (재생 많은 순). q: 이름 검색, unknown: 연도를 모르는 앨범만."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return list_albums(_album_pairs_for(df), _year_lookup, q, unknown, min(max(limit, 1), 200), offset)


class AlbumYearBody(BaseModel):
    artist: str = ""
    album: str
    year: int | None = None      # None: 수동 보정을 지운다


@app.post("/api/album-years/override")
def album_years_override(body: AlbumYearBody):
    """앨범 발매연도를 직접 정한다 (data/rules/album_years.txt 에 저장, 자동 조회보다 항상 우선). year 가 없으면 그 보정을 지운다."""
    try:
        album_years.set_override(body.artist, body.album, body.year)
    except ValueError as e:
        return {"error": str(e)}
    entry = _year_lookup.get(body.artist, body.album)
    return {"ok": True, "year": entry.get("year") if entry else None, "src": entry.get("src") if entry else None}


@app.get("/api/album-mbid")
def album_mbid_get(artist: str = "", album: str = ""):
    """이 앨범에 직접 지정해 둔 MusicBrainz 앨범(release group) ID. 없으면 mbid 가 None. 네트워크를 쓰지 않는다."""
    return {"mbid": album_mbid.get(artist, album)}


class AlbumMbidBody(BaseModel):
    artist: str = ""
    album: str
    mbid: str | None = None      # MusicBrainz 앨범 주소 또는 ID. None: 직접 지정을 지운다


@app.post("/api/album-mbid")
def album_mbid_set(body: AlbumMbidBody):
    """
    앨범의 MusicBrainz 앨범(release group)을 직접 지정한다 (data/rules/album_mbid.txt). 이름 검색 대신 이 ID 로 커버·발매 연도를 정한다.
    ID 를 MusicBrainz 에서 한 번 확인(조회 1~2건)하고, 없는 ID 거나 일시적 오류면 아무것도 저장하지 않는다. mbid 가 없으면 지정을 지운다.
    """
    from app.lastfm.album_art import _cache_path as art_cache_path
    from app.musicbrainz import MusicBrainz

    artist, album = body.artist.strip(), body.album.strip()
    lock = DATA_DIR / album_years.LOCK_NAME
    if not album_years.acquire_lock(lock):          # 발매연도를 채우는 중이면 같은 캐시 파일을 동시에 쓰지 않게 잠깐 기다려 달라고 한다
        return {"error": "발매 연도를 채우는 중이에요. 끝난 뒤에 다시 해 주세요."}
    try:
        result = album_mbid.apply(artist, album, body.mbid, MusicBrainz(), DATA_DIR / album_years.CACHE_NAME, art_cache_path(artist, album))
    except ValueError as e:
        return {"error": str(e)}
    finally:
        album_years.release_lock(lock)
    entry = _year_lookup.get(artist, album)
    return {"ok": True, **result, "year": entry.get("year") if entry else None, "year_src": entry.get("src") if entry else None}


ALBUM_YEAR_FILL_LIMIT = 25   # 한 번에 발매연도를 조회할 최대 앨범 수 (MusicBrainz 는 초당 1회라 앨범당 1~2초)


@app.post("/api/album-years/fill")
def album_years_fill(count: int = ALBUM_YEAR_FILL_LIMIT):
    """연도를 아직 모르는 앨범을 재생 많은 순으로 count개 조회해 data/album_years.json 에 채운다 (MusicBrainz 우선 · Apple 보조)."""
    count = max(1, min(count, 60))
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    lock = DATA_DIR / album_years.LOCK_NAME
    if not album_years.acquire_lock(lock):
        return {"error": "이미 앨범 연도를 채우는 중이에요(새로고침 뒤 백그라운드 조회 포함). 잠시 뒤에 다시 눌러 주세요."}
    try:
        cache_path = DATA_DIR / album_years.CACHE_NAME
        cache = album_years.load_cache(cache_path)
        apple = album_years.load_apple_years(os.environ.get("APPLE_ACTIVITY_DIR"))
        stats = album_years.fill_years(
            album_years.album_pairs(df), cache, album_years.MusicBrainzClient(), apple, album_years.load_overrides(), limit=count
        )
        album_years.save_cache(cache_path, cache)
    finally:
        album_years.release_lock(lock)
    return stats


_REGISTRY_BUSY = {"error": "다른 앨범 이름 조회가 진행 중이에요. 끝난 뒤에 다시 눌러 주세요."}
ALBUM_REGISTRY_REFRESH_LIMIT = 60   # 새로고침 뒤 백그라운드로 MusicBrainz 이름을 확인할 최대 앨범 수 (처음 쌓인 것은 여러 번에 나눠 끝난다)


def _start_registry_check(limit: int = 0, after: "subprocess.Popen | None" = None) -> bool:
    """앨범 이름 확인 스크립트를 백그라운드로 시작한다 (limit 0 = 전부). after 가 있으면 그 프로세스가 끝난 뒤에 (MusicBrainz 호출이 겹치지 않게).
    이미 돌고 있으면 False."""
    if album_registry.is_running(DATA_DIR):
        return False
    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent.parent / "scripts" / "check_album_registry.py"), "--json", "--limit", str(limit)]

    def launch():
        if after is not None:
            after.wait()
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    if after is None:
        launch()
    else:
        threading.Thread(target=launch, daemon=True).start()
    return True


def _renamed_albums() -> dict:
    return album_registry.renamed_map(title_merge.load_rules(TITLE_MERGE_FILE))


@app.get("/api/album-registry")
def album_registry_list(state: str = "unregistered", q: str = "", offset: int = 0, limit: int = 30):
    """앨범 이름 맞추기 목록 (재생 많은 순). state: unregistered(MusicBrainz 에 없음) / unchecked / ignored / registered / renamed_missing(이름을 바꿨는데도 못 찾음) / all.
    running: 백그라운드 확인이 돌고 있는지."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    if state not in ("unregistered", "unchecked", "ignored", "registered", "renamed_missing", "all"):
        return {"error": "state 는 unregistered, unchecked, ignored, registered, renamed_missing, all 중 하나여야 합니다."}
    cache = album_registry.load_cache(DATA_DIR / album_registry.CACHE_NAME)
    out = album_registry.list_items(_album_pairs_for(df), cache, state, q, min(max(limit, 1), 100), max(offset, 0), _renamed_albums())
    return {**out, "running": album_registry.is_running(DATA_DIR)}


@app.post("/api/album-registry/scan")
def album_registry_scan():
    """아직 확인하지 않은 앨범을 전부 MusicBrainz 에서 확인하는 일을 백그라운드로 시작한다 (재생 많은 순, 앨범 하나에 1~3초).
    화면을 닫아도 계속되고, 같은 일을 터미널에서 scripts/check_album_registry.py 로 돌릴 수도 있다."""
    if _start_registry_check(0):
        return {"started": True}
    return {"started": False, "error": "이미 확인이 진행 중이에요."}


class AlbumRegistryBody(BaseModel):
    artist: str
    album: str
    ignored: bool | None = None       # 주면 '그대로 두기' 표시를 바꾼다. 없으면 다시 확인한다.


@app.post("/api/album-registry/item")
def album_registry_item(body: AlbumRegistryBody):
    """한 앨범을 다시 확인하거나(ignored 없음), '그대로 두기' 표시를 켜고 끈다(ignored 있음)."""
    if not album_registry.try_lock(DATA_DIR):
        return _REGISTRY_BUSY
    try:
        path = DATA_DIR / album_registry.CACHE_NAME
        cache = album_registry.load_cache(path)
        if body.ignored is not None:
            if not album_registry.set_ignored(cache, body.artist, body.album, body.ignored):
                return {"error": "아직 확인하지 않은 앨범이에요."}
        elif album_registry.check_one(cache, MusicBrainz(), body.artist, body.album) != "ok":
            return {"error": "MusicBrainz 에 연결하지 못했어요. 잠시 뒤에 다시 시도해 주세요."}
        album_registry.save_cache(path, cache)
        entry = cache.get(album_years.cache_key(body.artist, body.album))
    finally:
        album_registry.unlock(DATA_DIR)
    return {"state": album_registry.state_of(entry, _renamed_albums().get(album_years.cache_key(body.artist, body.album))), "candidates": (entry or {}).get("candidates", []), "mb_artist": (entry or {}).get("mb_artist"), "mb_title": (entry or {}).get("mb_title")}


@app.get("/api/album-registry/bulk-plan")
def album_registry_bulk_plan():
    """MusicBrainz 기준으로 한꺼번에 바꿀 아티스트·앨범 목록 (미리보기: 바꾸지 않는다)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    cache = album_registry.load_cache(DATA_DIR / album_registry.CACHE_NAME)
    locked = set(artist_merge.load_rules(ARTIST_MERGE_FILE))
    locked |= set(artist_merge.load_rules(ARTIST_MERGE_FILE).values())
    canonical = DATA_DIR / "artist_canonical.txt"                      # 자동 정리가 만든 변형 -> 통일 이름 목록도 이미 정해진 매핑이다
    if canonical.exists():
        for line in canonical.read_text(encoding="utf-8").splitlines():
            if " -> " in line and not line.startswith("#"):
                locked.update(x.strip() for x in line.split(" -> ", 1))
    return album_registry.bulk_plan(cache, df["artist"].value_counts().to_dict(), locked)


class BulkArtist(BaseModel):
    artist: str
    to: str


class BulkAlbum(BaseModel):
    artist: str
    album: str
    to: str


class BulkBody(BaseModel):
    artists: list[BulkArtist] = []
    albums: list[BulkAlbum] = []


def _run_json_script(script: str, extra: list[str]) -> dict | None:
    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent.parent / "scripts" / script), "--apply", "--json", *extra]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    lines = [ln for ln in run.stdout.splitlines() if ln.startswith("{")]
    return json.loads(lines[-1]) if run.returncode == 0 and lines else None


@app.post("/api/album-registry/bulk")
def album_registry_bulk(body: BulkBody):
    """고른 아티스트 이름·앨범 이름을 한꺼번에 바꾼다. 아티스트를 먼저 바꾸고(그 뒤 앨범 규칙은 새 아티스트 이름으로 남긴다),
    각각 규칙 파일에 남긴 뒤 정리 스크립트를 한 번씩만 돌려서 백업도 한 번씩만 만든다. 하나씩 검사해서 안 되는 것은 건너뛰고 이유를 알려 준다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    skipped, out = [], {"artists": 0, "albums": 0, "artist_rows": 0, "album_rows": 0, "backups": []}

    # 1) 아티스트
    variants = {b.artist.strip() for b in body.artists}
    todo, new_names = [], []
    for b in body.artists:
        check = artist_merge.preview(df, b.artist, b.to, ARTIST_MERGE_FILE, allow_new=True)
        if check["error"]:
            skipped.append({"what": f"아티스트 {b.artist}", "reason": check["error"]})
        elif b.to.strip() in variants:
            skipped.append({"what": f"아티스트 {b.artist}", "reason": f"‘{b.to}’ 도 이번에 바뀌는 이름이라 순서가 꼬여요. 하나씩 바꿔 주세요."})
        else:
            todo.append(b)
            if check["rename"]:
                new_names.append(b.to.strip())
    renamed = {b.artist.strip(): b.to.strip() for b in todo}
    if todo:
        before = artist_merge.add_rules(ARTIST_MERGE_FILE, [(b.artist, b.to) for b in todo])
        extra = [x for n in dict.fromkeys(new_names) for x in ("--allow-new", n)]
        try:
            res = _run_json_script("normalize_artists.py", extra)
        except Exception as e:  # noqa: BLE001
            res = None
            skipped.append({"what": "아티스트 적용", "reason": str(e)})
        if res is None:
            artist_merge.restore_rules(ARTIST_MERGE_FILE, before)
            renamed = {}
            skipped.append({"what": "아티스트 적용", "reason": "정리 스크립트가 실패해서 아티스트 규칙을 되돌렸어요."})
        else:
            out.update(artists=len(todo), artist_rows=res.get("changed_rows", 0))
            if res.get("backup"):
                out["backups"].append(res["backup"])
            df = get_filtered_df(None, None)           # 아티스트가 바뀐 뒤의 기록으로 앨범을 검사한다

    # 2) 앨범: 아티스트가 바뀌었으면 새 이름으로 규칙을 남긴다
    todo_albums = []
    for b in body.albums:
        artist = renamed.get(b.artist.strip(), b.artist.strip())
        check = title_merge.preview(df, "album", artist, b.album, b.to, TITLE_MERGE_FILE, True)
        if check["error"]:
            skipped.append({"what": f"앨범 {b.album}", "reason": check["error"]})
        else:
            todo_albums.append((artist, b.album, b.to))
    if todo_albums:
        before = title_merge.add_rules(TITLE_MERGE_FILE, [("album", a, v, c) for a, v, c in todo_albums])
        try:
            res = _run_json_script("normalize_titles.py", [])
        except Exception as e:  # noqa: BLE001
            res = None
            skipped.append({"what": "앨범 적용", "reason": str(e)})
        if res is None:
            title_merge.restore_rules(TITLE_MERGE_FILE, before)
            skipped.append({"what": "앨범 적용", "reason": "정리 스크립트가 실패해서 앨범 규칙을 되돌렸어요."})
        else:
            out.update(albums=len(todo_albums), album_rows=res.get("albums", 0))
            if res.get("backup"):
                out["backups"].append(res["backup"])
    return {**out, "skipped": skipped}


@app.get("/api/listening/hourly")
def listening_hourly(metric: str = "plays", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["hour"] = df["datetime_kst"].dt.hour

    hourly_counts = _grouped(df, "hour", metric).reindex(range(24), fill_value=0)

    return {
        "hours": list(range(24)),
        "counts": hourly_counts.tolist(),
        "metric": metric,
    }


@app.get("/api/listening/weekday")
def listening_weekday(metric: str = "plays", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["weekday"] = df["datetime_kst"].dt.day_of_week

    weekday_counts = _grouped(df, "weekday", metric).reindex(range(7), fill_value=0)
    weekday_labels = ["월", "화", "수", "목", "금", "토", "일"]

    return {
        "weekdays": weekday_labels,
        "counts": weekday_counts.tolist(),
        "metric": metric,
    }


@app.get("/api/listening/monthly")
def listening_monthly(metric: str = "plays", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["year_month"] = df["datetime_kst"].dt.strftime("%Y-%m")

    monthly_counts = _grouped(df, "year_month", metric).sort_index()

    return {
        "months": monthly_counts.index.tolist(),
        "counts": monthly_counts.values.tolist(),
        "metric": metric,
    }


@app.get("/api/listening/yearly")
def listening_yearly(metric: str = "plays", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["year"] = df["datetime_kst"].dt.year

    yearly_counts = _grouped(df, "year", metric).sort_index()

    return {
        "years": yearly_counts.index.tolist(),
        "counts": yearly_counts.values.tolist(),
        "metric": metric,
    }


@app.get("/api/overview/monthly-leaders")
def overview_monthly_leaders(start: str | None = None, end: str | None = None, metric: str = "plays"):
    """달마다 가장 많이 들은 아티스트. metric=plays(기본)는 재생 횟수, metric=time 은 들은 시간이 먼저."""
    if metric not in ("plays", "time"):
        return {"error": "metric은 plays 또는 time 이어야 합니다."}
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return {"metric": metric, "leaders": monthly_leaders(df, metric)}


@app.get("/api/music/top")
def music_top(
    category: str = "artist",
    limit: int = 20,
    metric: str = "plays",
    start: str | None = None,
    end: str | None = None,
):
    """Top 목록. metric=plays 는 재생 횟수 순, metric=time 은 청취 시간(횟수 x 곡 길이) 순."""
    by_time = metric == "time"
    column_map = {"artist": "artist", "track": "track", "album": "album"}
    if category not in column_map:
        return {"error": f"category는 {list(column_map.keys())} 중 하나여야 합니다."}

    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    column = column_map[category]
    full = df                                   # 꾸준함 계산은 기간 전체 기준 (항목별 필터 전)
    df = df[df[column].notna() & (df[column] != "")]
    if by_time:
        df = attach_durations(df)

    results = []
    if column == "artist":
        counts_all = df["artist"].value_counts()
        if by_time:
            secs = df["dur_sec"].fillna(0).groupby(df["artist"]).sum().sort_values(ascending=False, kind="stable").head(limit)
            for name, sec in secs.items():
                results.append({"name": name, "count": int(counts_all[name]), "seconds": int(sec), "artist": None, "_key": name})
        else:
            for name, count in counts_all.head(limit).items():
                results.append({"name": name, "count": int(count), "artist": None, "_key": name})
    else:
        # 곡명·앨범명만 같은 다른 아티스트의 항목(Untitled, Eureka 등)은 따로, 같은 앨범의 크레딧 표기 차이는 합쳐서 센다
        keys, reps, names = resolve_all(df, column)
        df = df.assign(_key=keys, _rep=reps, _name=names)
        sizes = df.groupby("_key").size()
        if by_time:
            order = df["dur_sec"].fillna(0).groupby(df["_key"]).sum().sort_values(ascending=False, kind="stable").head(limit)
        else:
            order = sizes.sort_values(ascending=False, kind="stable").head(limit)
        for key in order.index:
            rows = df[df["_key"] == key]
            rep = rows["_rep"].iloc[0]
            item = {"name": rows["_name"].iloc[0], "count": int(sizes[key]), "artist": rep or None, "_key": key}
            if by_time:
                item["seconds"] = int(order[key])
            if column == "track":
                # 커버용: 이 곡이 가장 많이 기록된 앨범
                albums = rows["album"]
                albums = albums[albums.notna() & (albums != "")]
                item["album"] = albums.value_counts().index[0] if len(albums) else None
                item["duration"] = durations.get(item["artist"] or "", item["name"])
            results.append(item)

    # 날짜 편향도: 월별 재생 분포 (처음 들은 달 ~ 마지막 달)
    stats, months = stats_for_keys(full, category, [r["_key"] for r in results])
    for r in results:
        r["consistency"] = stats.get(r.pop("_key"))
    return {"category": category, "metric": metric, "months": months, "results": results}


@app.get("/api/music/consistency")
def music_consistency(
    category: str = "track",
    min_plays: int = 20,
    min_months: int = 12,
    limit: int = 50,
    sort: str = "even",
    start: str | None = None,
    end: str | None = None,
):
    """꾸준히(고르게) 들은 항목 순위. sort=even 고른 순, sort=biased 한 시기에 몰린 순."""
    if category not in ("artist", "track", "album"):
        return {"error": "category는 artist, track, album 중 하나여야 합니다."}
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return compute_consistency(df, category, min_plays=min_plays, min_months=min_months, limit=limit, sort=sort)


@app.get("/api/taste/artists")
def taste_artists(
    page: int = 1,
    page_size: int = 20,
    start: str | None = None,
    end: str | None = None,
):
    api_key = os.environ.get("LASTFM_API_KEY") or None      # 없어도 된다: MusicBrainz 에서 찾는다

    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    result = get_artist_tags_page(df, api_key, page=page, page_size=page_size)
    return result


@app.post("/api/taste/cache-fetch")
def taste_cache_fetch(
    count: int = 20,
    start: str | None = None,
    end: str | None = None,
):
    """
    아티스트별 태그 표를 보지 않고도, 재생 횟수 순으로 아직 캐시가 없는 아티스트의
    태그를 count명만큼 미리 가져와 캐시에 채워 넣는다.
    """
    api_key = os.environ.get("LASTFM_API_KEY") or None      # 없어도 된다: MusicBrainz 에서 찾는다

    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    result = fetch_next_artist_tags(df, api_key, count=count)
    return result


@app.get("/api/taste/tag-distribution")
def taste_tag_distribution(start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    result = compute_tag_distribution(df)
    return result


@app.get("/api/race")
def race(cat: str = "artist", step: str = "month", top: int = 10, window: int = 0, start: str | None = None, end: str | None = None):
    """Bar chart race 데이터: 기간(월/주/일)마다 누적 재생 값을 개체(artist/album/track/tag)별로. window(일)를 주면 누적 대신 최근 window 일 롤링 값.
    어느 기간에든 상위 top 에 든 개체만 준다."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return build_race(df, cat, step, top, window=window)


@app.get("/api/taste/tag-compare")
def taste_tag_compare(month: str, start: str | None = None, end: str | None = None):
    """장르/태그 분포를 두 기간으로 겹쳐 비교한다: 지금 고른 기간(start~end, 없으면 전체) vs 비교 월(YYYY-MM). 비율(%)로 맞춰 돌려준다."""
    try:
        period = pd.Period(month, freq="M")
    except (ValueError, TypeError):
        return {"error": "비교 월은 YYYY-MM 형식이어야 합니다."}
    base_df = get_filtered_df(start, end)
    if base_df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    cmp_df = get_filtered_df(period.start_time.strftime("%Y-%m-%d"), period.end_time.strftime("%Y-%m-%d"))
    return compute_tag_comparison(base_df, cmp_df)


@app.get("/api/validate")
def validate():
    csv_path = find_scrobble_csv(DATA_DIR)
    if csv_path is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df = load_csv_safely(csv_path)
    result = validate_csv(df)
    return result


TAG_FILL_LIMIT = 25   # 새로고침 한 번에 태그를 조회할 최대 아티스트 수 (MusicBrainz 는 초당 1회라 아티스트당 약 2초)
FILL_LIMIT = 40   # 새로고침 한 번에 길이를 조회할 최대 곡 수 (MusicBrainz 는 곡당 1~3초)
ALBUM_YEAR_REFRESH_LIMIT = 40   # 새로고침 뒤 백그라운드로 발매연도를 조회할 최대 앨범 수 (MusicBrainz 는 초당 1회라 앨범당 1~2초)


FETCH_TIMEOUT = 600   # Last.fm 받기 최대 시간(초). 넘으면 멈추지만 callData 가 중간까지 저장해 두므로 다음에 이어 받는다


def _last_json_line(stdout: str) -> dict | None:
    """스크립트 출력에서 마지막 JSON 한 줄 (없거나 깨졌으면 None)."""
    for line in reversed((stdout or "").splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                return None
    return None


refresh_progress = RefreshProgress()                # 1) 스크로블 묶음 (받기 → 정리 → 표기 통일)
meta_progress = RefreshProgress(META_STEPS)         # 2) 부가 정보 묶음 (곡 길이 → 태그 → 발매연도), 스크로블 반영 뒤 백그라운드
_PROGRESS_LINE = re.compile(r"\[progress\] (\d+)/(\d+)")


def _run_fetch(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """callData.py 를 돌리면서, 스크립트가 stderr 로 알리는 "[progress] 페이지/전체" 를 진행률에 반영한다."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err_chunks: list[str] = []

    def read_err():
        buf = ""
        while True:
            ch = proc.stderr.read(1)
            if not ch:
                break
            err_chunks.append(ch)
            if ch in "\r\n":
                m = _PROGRESS_LINE.search(buf)
                if m:
                    refresh_progress.sub(int(m.group(1)), int(m.group(2)), f"{m.group(1)}/{m.group(2)} 페이지")
                buf = ""
            else:
                buf += ch

    reader = threading.Thread(target=read_err, daemon=True)
    reader.start()
    timed_out = threading.Event()

    def kill():
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, kill)
    timer.start()
    try:
        out = proc.stdout.read()
        proc.wait()
    finally:
        timer.cancel()
    reader.join(timeout=2)
    proc.stdout.close()
    proc.stderr.close()
    if timed_out.is_set():
        raise subprocess.TimeoutExpired(cmd, timeout)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, "".join(err_chunks)[-2000:])


@app.get("/api/refresh/status")
def refresh_status():
    """새로고침 진행 상황 (단계 이름과 백분율). 화면이 새로고침 중에 짧게 물어 진행률 막대를 그린다."""
    return refresh_progress.snapshot()


@app.get("/api/refresh/meta-status")
def refresh_meta_status():
    """부가 정보(곡 길이·태그·발매연도) 채우기의 진행 상황과, 끝났다면 그 결과."""
    return meta_progress.snapshot()


_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "scripts"


@app.post("/api/refresh")
def refresh_scrobbles():
    """스크로블을 받아 정리하고(1단계) 바로 응답한다. 곡 길이·태그·발매연도(2단계)는 응답 뒤에 백그라운드로 채운다."""
    if meta_progress.snapshot()["running"]:
        # 2단계가 같은 CSV 를 읽는 중에 1단계가 파일을 고치면 서로 어긋날 수 있어서 기다리게 한다
        return {"success": False, "error": "곡 길이·태그·연도를 채우는 중이에요. 끝난 뒤에 다시 눌러 주세요."}
    if not refresh_progress.start():
        return {"success": False, "error": "이미 불러오는 중입니다. 끝날 때까지 기다려 주세요."}
    try:
        result = _refresh_scrobbles()
    finally:
        refresh_progress.finish()
    if result.get("success") and meta_progress.start():
        threading.Thread(target=_run_metadata, args=(_SCRIPTS_DIR,), daemon=True).start()
        result["metadata"] = {"started": True}
    return result


def _use_listenbrainz() -> bool:
    """.env 에 ListenBrainz 토큰이나 유저네임이 있으면 Last.fm 대신 ListenBrainz 에서 받는다 (Last.fm API 는 2026-12부터 Pro 전용).
    서버를 다시 켜지 않아도 바로 반영되도록 매번 .env 를 읽는다 (읽는 곳은 env_config 한 곳)."""
    return listenbrainz_configured()


def _refresh_scrobbles():
    scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
    script_path = scripts_dir / "callData.py"

    if _use_listenbrainz():
        cmd, service = [sys.executable, str(scripts_dir / "fetch_listenbrainz.py"), "--json"], "ListenBrainz"
        timeout_msg = "ListenBrainz 에서 받는 데 시간이 오래 걸려 멈췄어요. 파일은 바뀌지 않았고, 다시 누르면 처음부터 다시 받습니다."
    else:
        username = lastfm_username()
        if not username:
            return {"success": False, "error": "Last.fm 유저네임이 설정되지 않았습니다. 데이터 구역 → 설정에서 넣어 주세요."}
        cmd, service = [sys.executable, str(script_path), username, "--json"], "Last.fm"
        # callData 는 오래된 페이지부터 받아 중간중간 저장하므로, 다시 누르면 저장된 곳 뒤부터 이어 받는다
        timeout_msg = "Last.fm 에서 받는 데 시간이 오래 걸려 멈췄어요. 받은 기록은 중간까지 저장됐고, 다시 누르면 이어서 받습니다."

    refresh_progress.begin("fetch", f"{service}에서 새 스크롭 받는 중")
    try:
        result = _run_fetch(cmd, FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"success": False, "error": timeout_msg}

    fetch = _last_json_line(result.stdout)
    if result.returncode != 0:
        message = (fetch or {}).get("error") or result.stderr[-2000:]
        if fetch and fetch.get("saved"):
            message += f" (받은 {fetch.get('added', 0)}개는 저장했어요. 다시 누르면 이어서 받습니다.)"
        return {"success": False, "error": message, "fetch": fetch}

    # 새로 받은 기록에 전처리(가짜/중복 기록 제거)를 적용한다. 실패해도 새로고침 자체는
    # 성공으로 둔다 (원본은 백업되고, 지운 행은 data/preprocess_removed.csv 에 남는다).
    refresh_progress.begin("preprocess")
    preprocess = None
    pre_script = script_path.with_name("preprocess.py")
    try:
        pre = subprocess.run(
            [sys.executable, str(pre_script), "--apply", "--json"],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if pre.returncode == 0:
            json_lines = [ln for ln in pre.stdout.splitlines() if ln.startswith("{")]
            preprocess = json.loads(json_lines[-1]) if json_lines else None
        else:
            preprocess = {"error": (pre.stderr or pre.stdout)[-500:]}
    except subprocess.TimeoutExpired:
        preprocess = {"error": "전처리 실행 시간 초과"}
    except Exception as e:  # noqa: BLE001
        preprocess = {"error": str(e)}

    # 아티스트 표기도 통일한다 (대소문자·띄어쓰기 차이 + data/rules/artist_merge.txt 의 직접 병합 목록). 바꿀 행이 없으면 아무것도 쓰지 않는다.
    refresh_progress.begin("artists")
    artists_norm = None
    art_script = script_path.with_name("normalize_artists.py")
    try:
        art = subprocess.run(
            [sys.executable, str(art_script), "--apply", "--json"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if art.returncode == 0:
            json_lines = [ln for ln in art.stdout.splitlines() if ln.startswith("{")]
            artists_norm = json.loads(json_lines[-1]) if json_lines else None
        else:
            artists_norm = {"error": (art.stderr or art.stdout)[-500:]}
    except subprocess.TimeoutExpired:
        artists_norm = {"error": "아티스트 통일 실행 시간 초과"}
    except Exception as e:  # noqa: BLE001
        artists_norm = {"error": str(e)}

    # 전처리 뒤에 곡/앨범 제목 표기를 Last.fm 표기로 통일한다 (Apple 기록의 대소문자 차이로 같은 곡이
    # 둘로 갈라지는 것을 막는다). 바꿀 행이 없으면 파일을 건드리지 않고, 바꾸면 백업과 기록을 남긴다.
    refresh_progress.begin("titles")
    titles = None
    norm_script = script_path.with_name("normalize_titles.py")
    try:
        norm = subprocess.run(
            [sys.executable, str(norm_script), "--apply", "--json"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if norm.returncode == 0:
            json_lines = [ln for ln in norm.stdout.splitlines() if ln.startswith("{")]
            titles = json.loads(json_lines[-1]) if json_lines else None
        else:
            titles = {"error": (norm.stderr or norm.stdout)[-500:]}
    except subprocess.TimeoutExpired:
        titles = {"error": "제목 통일 실행 시간 초과"}
    except Exception as e:  # noqa: BLE001
        titles = {"error": str(e)}

    # 같은 재생이 Apple 기록(A)과 스크로블(L/B)로 두 번 들어간 것을 Apple 재생 로그 기준으로 정리한다 (scripts/dedupe_al_doubles.py).
    # Apple 데이터가 없거나, 마지막 정리 뒤로 Apple 내보내기와 판정 범위의 기록이 그대로면 로그를 읽지 않고 바로 끝난다.
    refresh_progress.begin("doubles")
    doubles = None
    try:
        dd = subprocess.run(
            [sys.executable, str(script_path.with_name("dedupe_al_doubles.py")), "--apply", "--if-needed", "--json"],
            capture_output=True,
            text=True,
            timeout=600,
        )
        doubles = _last_json_line(dd.stdout) if dd.returncode == 0 else {"error": (dd.stderr or dd.stdout)[-500:]}
    except subprocess.TimeoutExpired:
        doubles = {"error": "이중 기록 정리 시간 초과"}
    except Exception as e:  # noqa: BLE001
        doubles = {"error": str(e)}

    # 곡 길이·태그·발매연도는 여기서 기다리지 않는다: 응답 뒤에 _run_metadata 가 백그라운드로 채운다.
    return {"success": True, "output": result.stdout[-2000:], "fetch": fetch, "preprocess": preprocess, "artists": artists_norm,
            "titles": titles, "doubles": doubles}


def _run_metadata(scripts_dir: Path) -> None:
    """부가 정보 묶음을 돌리고 결과를 meta_progress 에 남긴다. 어떤 일이 있어도 진행 상태는 끝낸다."""
    try:
        meta_progress.set_result(_fill_metadata(scripts_dir / "callData.py"))
    except Exception as e:  # noqa: BLE001
        meta_progress.set_result({"error": str(e)})
    finally:
        meta_progress.finish()


def _fill_metadata(script_path: Path) -> dict:
    """스크로블 반영 뒤에 채우는 부가 정보: 새 곡 길이 → 새 아티스트 태그 → 새 앨범 발매연도. 모두 실패해도 스크로블 기록에는 영향이 없다."""
    # ListenBrainz 매핑(곡·앨범·아티스트 MBID)으로 곡 길이·앨범 커버·장르 태그를 먼저 정확하게 채운다. 이름 검색(아래 단계)은
    # 여기서 못 채운 것만 하면 된다. ListenBrainz 설정이 없으면 건너뛴다.
    meta_progress.begin("lbmeta")
    lbmeta_result = None
    if _use_listenbrainz():
        try:
            lb_run = subprocess.run(
                [sys.executable, str(script_path.with_name("fill_from_listenbrainz.py")), "--json"],
                capture_output=True,
                text=True,
                timeout=240,
            )
            lbmeta_result = _last_json_line(lb_run.stdout) or {"error": (lb_run.stderr or lb_run.stdout)[-300:]}
        except subprocess.TimeoutExpired:
            lbmeta_result = {"error": "ListenBrainz 매핑 조회 시간 초과 (다음에 이어서 합니다)"}
        except Exception as e:  # noqa: BLE001
            lbmeta_result = {"error": str(e)}

    # 새로 생긴 곡의 길이를 채운다 (이미 아는 곡은 건너뛰고, 한 번에 FILL_LIMIT 곡까지만 해서 버튼이 오래 걸리지 않게
    # 한다. 남은 곡은 다음에 불러올 때 이어서 한다). 길이를 못 찾아도 새로고침은 성공이다.
    meta_progress.begin("durations")
    durations_result = None
    dur_script = script_path.with_name("fill_durations.py")
    try:
        dur_run = subprocess.run(
            [sys.executable, str(dur_script), "--json", "--limit", str(FILL_LIMIT)],
            capture_output=True,
            text=True,
            timeout=240,
        )
        if dur_run.returncode == 0:
            json_lines = [ln for ln in dur_run.stdout.splitlines() if ln.startswith("{")]
            durations_result = json.loads(json_lines[-1]) if json_lines else None
        else:
            durations_result = {"error": (dur_run.stderr or dur_run.stdout)[-300:]}
    except subprocess.TimeoutExpired:
        durations_result = {"error": "곡 길이 조회 시간 초과 (다음에 이어서 합니다)"}
    except Exception as e:  # noqa: BLE001
        durations_result = {"error": str(e)}

    # 새 아티스트의 태그(장르)도 소량 채운다 (Taste 탭 분포가 일부 아티스트만 덮는 것을 줄인다). 실패해도 새로고침은 성공이다.
    meta_progress.begin("tags")
    tags_result = None
    tag_script = script_path.with_name("fill_artist_tags.py")
    if tag_script.exists():                     # Last.fm 키가 없어도 MusicBrainz 에서 태그를 찾는다
        try:
            tag_run = subprocess.run(
                [sys.executable, str(tag_script), "--json", "--limit", str(TAG_FILL_LIMIT)],
                capture_output=True,
                text=True,
                timeout=180,
            )
            if tag_run.returncode == 0:
                json_lines = [ln for ln in tag_run.stdout.splitlines() if ln.startswith("{")]
                tags_result = json.loads(json_lines[-1]) if json_lines else None
            else:
                tags_result = {"error": (tag_run.stderr or tag_run.stdout)[-300:]}
        except subprocess.TimeoutExpired:
            tags_result = {"error": "태그 조회 시간 초과 (다음에 이어서 합니다)"}
        except Exception as e:  # noqa: BLE001
            tags_result = {"error": str(e)}

    # 새 앨범의 발매연도(Music by decade)는 응답을 기다리게 하지 않고 백그라운드로 채운다. MusicBrainz 는 초당 1회 제한이라 앨범당
    # 1~2초가 걸려서, 기다리면 새로고침이 수십 초 멈춘 것처럼 보인다. 이미 채우는 중이면 스크립트가 잠금을 보고 바로 끝난다.
    meta_progress.begin("years")
    years_result = None
    years_script = script_path.with_name("fill_album_years.py")
    try:
        years_proc = subprocess.Popen(
            [sys.executable, str(years_script), "--json", "--limit", str(ALBUM_YEAR_REFRESH_LIMIT)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        years_result = {"started": True}
        # 같은 MusicBrainz 를 쓰는 앨범 이름 확인은 연도 조회가 끝난 뒤에 이어서 한다 (두 프로세스가 동시에 부르면 초당 1회를 넘는다)
        years_result["registry"] = _start_registry_check(ALBUM_REGISTRY_REFRESH_LIMIT, after=years_proc)
    except Exception as e:  # noqa: BLE001
        years_result = {"error": str(e)}

    return {"listenbrainz": lbmeta_result, "durations": durations_result, "tags": tags_result, "album_years": years_result}


@app.get("/api/taste/evolution")
def taste_evolution(
    start: str | None = None,
    end: str | None = None,
    mode: str = "fixed",
):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    if mode == "dynamic":
        result = compute_tag_evolution_dynamic(df)
    else:
        result = compute_tag_evolution(df)

    return result

@app.get("/api/diversity")
def diversity(start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    result = compute_diversity(df)
    return result

@app.get("/api/artist-missing")
def artist_missing(limit: int = 200):
    """artist 가 빈 행을 (곡, 앨범)으로 묶은 목록과 후보 아티스트. 기간 필터는 적용하지 않는다(전체 기록)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return missing_groups(df, min(max(1, limit), 1000))


class ArtistFillItem(BaseModel):
    track: str
    album: str = ""
    artist: str


class ArtistFillBody(BaseModel):
    assignments: list[ArtistFillItem]


@app.post("/api/artist-fill")
def artist_fill(body: ArtistFillBody):
    """빈 artist 를 직접 채운다. 이미 있는 아티스트와 표기만 다르면 기존 표기로 합친다. 백업과 변경 기록(data/artist_fill_log.csv)을 남긴다."""
    try:
        with data_lock(DATA_DIR, timeout=10):
            return apply_assignments(DATA_DIR, [a.model_dump() for a in body.assignments])
    except (ValueError, DataLockTimeout) as e:
        return {"error": str(e)}


ARTIST_MERGE_FILE = rules.path("artist_merge.txt")        # data/rules/ (사용자 규칙, 병합 화면이 직접 쓴다)


@app.get("/api/artist-merge/preview")
def artist_merge_preview(variant: str = "", canonical: str = "", rename: bool = False):
    """rename=true 는 "이름 바꾸기": canonical 이 기록에 없는 새 이름이어도 된다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return artist_merge.preview(df, variant, canonical, ARTIST_MERGE_FILE, allow_new=rename)


@app.get("/api/artist-merge/rules")
def artist_merge_rules():
    """지금까지 직접 합치기로 정한 규칙 (변형 -> 통일 이름)과, 그 변형 이름이 아직 기록에 남아 있는지."""
    df = get_filtered_df(None, None)
    present = set(df["artist"].unique()) if df is not None else set()
    return {
        "rules": [
            {"variant": v, "canonical": c, "pending": v in present, "restorable": artist_merge.restorable_rows(df, DATA_DIR, v, c) if df is not None else 0}
            for v, c in artist_merge.load_rules(ARTIST_MERGE_FILE).items()
        ]
    }


class ArtistMergeBody(BaseModel):
    variant: str
    canonical: str
    rename: bool = False      # True: 이름 바꾸기 (canonical 이 기록에 없는 새 이름이어도 된다)


@app.post("/api/artist-merge")
def artist_merge_apply(body: ArtistMergeBody):
    """variant 아티스트의 모든 기록을 canonical 로 합친다. 규칙을 data/rules/artist_merge.txt 에 남기고 normalize_artists.py 로 반영한다(백업·기록 포함)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    check = artist_merge.preview(df, body.variant, body.canonical, ARTIST_MERGE_FILE, allow_new=body.rename)
    if check["error"]:
        return {"error": check["error"]}
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "normalize_artists.py"
    before = artist_merge.add_rule(ARTIST_MERGE_FILE, body.variant, body.canonical)
    cmd = [sys.executable, str(script), "--apply", "--json"]
    if body.rename and check["rename"]:
        cmd += ["--allow-new", body.canonical.strip()]       # 새 이름은 이번 실행에서만 허용한다 (적용되면 이후엔 기록에 있는 이름이 된다)
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        json_lines = [ln for ln in run.stdout.splitlines() if ln.startswith("{")]
        result = json.loads(json_lines[-1]) if run.returncode == 0 and json_lines else None
    except Exception as e:  # noqa: BLE001
        artist_merge.restore_rules(ARTIST_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {e}"}
    if result is None:
        artist_merge.restore_rules(ARTIST_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {(run.stderr or run.stdout)[-300:]}"}
    return {"applied_rows": result.get("changed_rows", 0), "backup": result.get("backup"), "variant": body.variant, "canonical": body.canonical, "rename": bool(check["rename"])}


@app.post("/api/artist-merge/undo")
def artist_merge_undo(body: ArtistMergeBody):
    """합치기를 되돌린다: 규칙을 지우고 그때 이름이 바뀐 행을 원래 이름으로 복원한다(백업·변경 기록 포함)."""
    try:
        with data_lock(DATA_DIR, timeout=10):
            return artist_merge.undo_merge(DATA_DIR, ARTIST_MERGE_FILE, DATA_DIR / "artist_canonical.txt", body.variant, body.canonical)
    except (ValueError, DataLockTimeout) as e:
        return {"error": str(e)}


TITLE_MERGE_FILE = rules.path("title_merge.txt")        # data/rules/ (사용자 규칙, 병합 화면이 직접 쓴다)


@app.get("/api/title-merge/titles")
def title_merge_titles(kind: str = "album", artist: str = ""):
    """한 아티스트의 앨범/곡 표기별 행 수(Apple/Last.fm). 합칠 두 표기를 고르는 데 쓴다."""
    if kind not in ("album", "track"):
        return {"error": "kind 는 album 또는 track 이어야 합니다."}
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return {"kind": kind, "artist": artist, "titles": title_merge.titles_of(df, artist, kind)}


@app.get("/api/title-merge/preview")
def title_merge_preview(kind: str = "album", artist: str = "", variant: str = "", canonical: str = ""):
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return title_merge.preview(df, kind, artist, variant, canonical, TITLE_MERGE_FILE)


@app.get("/api/title-merge/rules")
def title_merge_rules():
    """직접 합치기로 정한 앨범/곡 규칙과, 되돌리면 복원될 행 수."""
    df = get_filtered_df(None, None)
    rules = []
    for r in title_merge.load_rules(TITLE_MERGE_FILE):
        present = df is not None and bool(((df["artist"] == r["artist"]) & (df[r["kind"]] == r["variant"])).any())
        rules.append({**r, "pending": present, "restorable": title_merge.restorable_rows(df, DATA_DIR, r["kind"], r["artist"], r["variant"], r["canonical"]) if df is not None else 0})
    return {"rules": rules}


class TitleMergeBody(BaseModel):
    kind: str
    artist: str
    variant: str
    canonical: str
    allow_new: bool = False        # 통일 표기가 이 아티스트의 기록에 아직 없어도 된다 (앨범 이름 맞추기: MusicBrainz 에 등록된 이름으로 바꿀 때)


@app.post("/api/title-merge")
def title_merge_apply(body: TitleMergeBody):
    """한 아티스트 안에서 variant 제목의 모든 기록을 canonical 로 합친다. 규칙을 data/rules/title_merge.txt 에 남기고 normalize_titles.py 로 반영한다(백업·기록 포함)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    check = title_merge.preview(df, body.kind, body.artist, body.variant, body.canonical, TITLE_MERGE_FILE, body.allow_new)
    if check["error"]:
        return {"error": check["error"]}
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "normalize_titles.py"
    before = title_merge.add_rule(TITLE_MERGE_FILE, body.kind, body.artist, body.variant, body.canonical)
    try:
        run = subprocess.run([sys.executable, str(script), "--apply", "--json"], capture_output=True, text=True, timeout=120)
        json_lines = [ln for ln in run.stdout.splitlines() if ln.startswith("{")]
        result = json.loads(json_lines[-1]) if run.returncode == 0 and json_lines else None
    except Exception as e:  # noqa: BLE001
        title_merge.restore_rules(TITLE_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {e}"}
    if result is None:
        title_merge.restore_rules(TITLE_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {(run.stderr or run.stdout)[-300:]}"}
    field = "tracks" if body.kind == "track" else "albums"
    return {"applied_rows": result.get(field, 0), "backup": result.get("backup"), "kind": body.kind, "artist": body.artist, "variant": body.variant, "canonical": body.canonical}


@app.get("/api/title-merge/albums")
def title_merge_albums(artist: str = ""):
    """짝지을 만한 앨범 목록 (Apple 쪽에만 있는 곡 제목과 Last.fm 쪽에만 있는 곡 제목이 모두 있는 앨범)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return {"artist": artist, "albums": title_merge.unpaired_albums(df, artist)}


@app.get("/api/title-merge/album-pairing")
def title_merge_album_pairing(artist: str = "", album: str = ""):
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return title_merge.album_pairing(df, artist, album, durations.get)


class TitlePair(BaseModel):
    variant: str
    canonical: str


class TitleBulkBody(BaseModel):
    artist: str
    pairs: list[TitlePair]
    kind: str = "track"


@app.get("/api/title-merge/merged-artists")
def title_merge_merged_artists():
    """내가 이름을 합친 아티스트(통일 이름)와 그 앨범·곡 짝짓기가 남은 개수."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return {"artists": title_merge.merged_artist_overview(df, artist_merge.load_rules(ARTIST_MERGE_FILE))}


@app.get("/api/title-merge/artist-albums")
def title_merge_artist_albums(artist: str = ""):
    """한 아티스트의 앨범 표기 짝짓기 재료 (Apple 쪽에만 있는 앨범 / Last.fm 앨범)."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return title_merge.artist_album_pairing(df, artist)


@app.post("/api/title-merge/bulk")
def title_merge_bulk(body: TitleBulkBody):
    """한 아티스트의 곡 또는 앨범 여러 쌍을 한꺼번에 합친다 (짝짓기 화면). 규칙을 모두 남기고 normalize_titles.py 를 한 번 실행한다. 합칠 수 없는 쌍은 사유와 함께 건너뛴다."""
    if body.kind not in ("track", "album"):
        return {"error": "kind 는 track 또는 album 이어야 합니다."}
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    ok, skipped = title_merge.bulk_check(df, body.artist, [p.model_dump() for p in body.pairs], TITLE_MERGE_FILE, body.kind)
    if not ok:
        return {"applied_pairs": 0, "applied_rows": 0, "backup": None, "skipped": skipped}
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "normalize_titles.py"
    before = title_merge.add_rule(TITLE_MERGE_FILE, body.kind, body.artist, ok[0]["variant"], ok[0]["canonical"])
    for p in ok[1:]:
        title_merge.add_rule(TITLE_MERGE_FILE, body.kind, body.artist, p["variant"], p["canonical"])
    try:
        run = subprocess.run([sys.executable, str(script), "--apply", "--json"], capture_output=True, text=True, timeout=120)
        json_lines = [ln for ln in run.stdout.splitlines() if ln.startswith("{")]
        result = json.loads(json_lines[-1]) if run.returncode == 0 and json_lines else None
    except Exception as e:  # noqa: BLE001
        title_merge.restore_rules(TITLE_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {e}"}
    if result is None:
        title_merge.restore_rules(TITLE_MERGE_FILE, before)
        return {"error": f"병합 실행에 실패했어요: {(run.stderr or run.stdout)[-300:]}"}
    return {"applied_pairs": len(ok), "applied_rows": sum(p["rows"] for p in ok), "backup": result.get("backup"), "skipped": skipped}


@app.post("/api/title-merge/undo")
def title_merge_undo(body: TitleMergeBody):
    try:
        with data_lock(DATA_DIR, timeout=10):
            return title_merge.undo_merge(DATA_DIR, TITLE_MERGE_FILE, body.kind, body.artist, body.variant, body.canonical)
    except (ValueError, DataLockTimeout) as e:
        return {"error": str(e)}


@app.get("/api/search")
def search(q: str = "", limit: int = 6, start: str | None = None, end: str | None = None):
    """아티스트·앨범·곡 이름 검색 (선택한 기간 안의 기록 기준)."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return search_library(df, q, min(max(1, limit), 20))


@app.get("/api/library/list")
def library_list(category: str = "artist", offset: int = 0, limit: int = 50, metric: str = "plays", start: str | None = None, end: str | None = None, with_seconds: bool = False):
    """Last.fm 라이브러리 같은 순위 목록 (artist/album/track)."""
    if category not in ("artist", "album", "track"):
        return {"error": "category는 artist, album, track 중 하나여야 합니다."}
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return ranked_page(df, category, max(0, offset), min(max(1, limit), 200), "time" if metric == "time" else "plays", with_seconds)


@app.get("/api/library/artist")
def library_artist(name: str, start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return artist_detail(df, name) or {"error": "해당 아티스트의 기록이 없습니다."}


@app.get("/api/library/album")
def library_album(name: str, artist: str = "", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return album_detail(df, artist or None, name) or {"error": "해당 앨범의 기록이 없습니다."}


@app.get("/api/library/track")
def library_track(name: str, artist: str = "", offset: int = 0, limit: int = 50, album: str = "", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return track_detail(df, artist or None, name, max(0, offset), min(max(1, limit), 200), album or None) or {"error": "해당 곡의 기록이 없습니다."}


FAVORITES_PATH = DATA_DIR / favorites.FILE_NAME


@app.get("/api/favorites")
def favorites_list():
    """좋아요한 곡 목록 (최근에 누른 순). 기록이 없는 곡도 found=False 로 남겨 둔다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return {"items": favorites.list_favorites(FAVORITES_PATH, df)}


class FavoriteBody(BaseModel):
    artist: str | None = None
    track: str
    favorite: bool = True


@app.post("/api/favorites")
def favorites_set(body: FavoriteBody):
    """곡 하나의 좋아요를 켜거나 끈다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        changed = favorites.set_favorite(FAVORITES_PATH, df, body.artist, body.track, body.favorite)
    except ValueError as e:
        return {"error": str(e)}
    return {"ok": True, "changed": changed, "items": favorites.list_favorites(FAVORITES_PATH, df)}


TOPSTER_PATH = DATA_DIR / topster_store.FILE_NAME


@app.get("/api/topster/presets")
def topster_presets(start: str | None = None, end: str | None = None):
    """탑스터 프리셋 목록과 연대·장르 선택지(재생 많은 순), 연도·장르를 아는 재생 비율."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return topster.presets_info(df)


@app.get("/api/topster/candidates")
def topster_candidates(preset: str = "top", start: str | None = None, end: str | None = None, genre: str = "", decade: int | None = None,
                       artist: str = "", limit: int = topster.DEFAULT_COLS * topster.DEFAULT_ROWS, min_plays: int = topster.MIN_PLAYS,
                       metric: str = "plays"):
    """프리셋이 고른 탑스터 후보 앨범 (재생 수 → 처음 들은 날 → 이름 순; metric=time 이면 청취 시간이 먼저). 후보가 모자라면 모자란 채로 돌려준다."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        return topster.candidates(df, preset, {"genre": genre, "decade": decade, "artist": artist}, limit, min_plays, metric=metric)
    except ValueError as e:
        return {"error": str(e)}


class TopsterResolveBody(BaseModel):
    slots: list[dict | None]


@app.post("/api/topster/resolve")
def topster_resolve(body: TopsterResolveBody):
    """저장한 칸들을 지금 기록 기준의 앨범으로 다시 찾는다 (이름 병합 뒤에도 이어진다). 못 찾으면 found=false."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        rename_rules = title_merge.load_rules(TITLE_MERGE_FILE)
    except OSError:
        rename_rules = []
    return {"slots": topster.resolve_slots(df, body.slots[: topster.MAX_COLS * topster.MAX_ROWS], rename_rules)}


@app.get("/api/topster/saved")
def topster_saved_list():
    """저장한 탑스터 목록 (data/topsters.json)."""
    return {"items": topster_store.load(TOPSTER_PATH)}


class TopsterSaveBody(BaseModel):
    item: dict


@app.post("/api/topster/saved")
def topster_saved_set(body: TopsterSaveBody):
    """탑스터를 저장한다 (id 가 있으면 덮어쓰기, 없으면 새로 만들기. 복제는 id 없이 보낸다)."""
    try:
        item = topster_store.upsert(TOPSTER_PATH, body.item)
    except ValueError as e:
        return {"error": str(e)}
    return {"ok": True, "item": item, "items": topster_store.load(TOPSTER_PATH)}


@app.delete("/api/topster/saved")
def topster_saved_delete(id: str):
    """저장한 탑스터를 지운다 (화면이 확인 창을 거친다)."""
    return {"ok": True, "removed": topster_store.delete(TOPSTER_PATH, id), "items": topster_store.load(TOPSTER_PATH)}


class SelectionItem(BaseModel):
    kind: str
    name: str
    artist: str | None = None


class SelectionBody(BaseModel):
    items: list[SelectionItem]


def _selection_df(body: SelectionBody, start: str | None, end: str | None):
    df = get_filtered_df(start, end)
    return df, selection.normalize_items([i.model_dump() for i in body.items])


@app.post("/api/selection/summary")
def selection_summary(body: SelectionBody, start: str | None = None, end: str | None = None):
    """선택한 아티스트·앨범의 항목별 재생 수와 합집합 합계 (선택 기간 안의 기록 기준)."""
    df, items = _selection_df(body, start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return selection.summarize(df, items)


@app.post("/api/selection/csv")
def selection_csv(body: SelectionBody, start: str | None = None, end: str | None = None):
    """선택한 항목의 기록만 CSV 로 내려준다."""
    df, items = _selection_df(body, start, end)
    if df is None:
        return Response(content="data 폴더에 csv 파일이 없습니다.", status_code=404, media_type="text/plain; charset=utf-8")
    if not items:
        return Response(content="선택한 항목이 없습니다.", status_code=400, media_type="text/plain; charset=utf-8")
    return Response(
        content=selection.export_csv(df, items).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="analyse-your-music_selection.csv"'},
    )


@app.post("/api/selection/prompt")
def selection_prompt(body: SelectionBody, start: str | None = None, end: str | None = None):
    """선택한 항목만 담은 AI 분석용 프롬프트."""
    df, items = _selection_df(body, start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    if not items:
        return {"error": "선택한 항목이 없습니다."}
    result = selection.build_selection_prompt(df, items)
    if result["prompt"] is None:
        return {"error": "선택한 항목의 기록이 이 기간에 없습니다."}
    return result


@app.get("/api/album-art")
def album_art(artist: str = "", album: str = ""):
    """앨범 커버 주소를 반환한다. 사용자가 직접 올린 커버가 있으면 그것을, 없으면 Last.fm album.getInfo(디스크 캐시)를 쓴다."""
    manual = cover_overrides.get_url("album", artist, album)
    if manual:
        return {"url": manual, "cached": True, "source": "manual"}
    key = os.environ.get("LASTFM_API_KEY") or None                                     # 키가 없거나 Pro 가 아니면 Cover Art Archive
    result = get_album_art(artist, album, key)
    if result.get("url") or not artist or not album:
        return result
    # 곡 화면은 곡을 부른 아티스트(예: Lia)로 묻지만 앨범은 다른 이름(VISUAL ARTS / Key)으로 등록돼 있을 수 있다 → 그 앨범을 가장 많이 들은 아티스트로 한 번 더
    df = get_filtered_df(None, None)
    if df is not None and "album" in df and "artist" in df:
        # 앨범 이름은 띄어쓰기·기호 차이("A/B" 와 "A / B")를 무시하고 같은 앨범으로 본다 (정규화해서 같을 때만)
        want = norm(album)
        same = [a for a in df["album"].dropna().unique() if norm(a) == want]
        main = df.loc[df["album"].isin(same), "artist"].value_counts()
        main = [a for a in main.index if a and a != artist]
        if main:
            manual = cover_overrides.get_url("album", main[0], album)
            if manual:
                return {"url": manual, "cached": True, "source": "manual"}
            spelled = df.loc[(df["artist"] == main[0]) & df["album"].isin(same), "album"].mode()
            alt = get_album_art(main[0], spelled.iloc[0] if len(spelled) else album, key)
            if alt.get("url"):
                return alt
    # 아티스트를 병합해서 이름이 바뀐 앨범: 병합 전 이름으로 이미 찾아 둔 커버가 있으면 그것을 쓴다 (캐시만 본다, 네트워크 없음)
    from app.analysis.keys import merged_sources
    from app.lastfm.album_art import cached_state
    for old in merged_sources(artist):
        if cached_state(old, album) == "hit":
            alt = get_album_art(old, album, key)
            if alt.get("url"):
                return alt
    return result


class CoverOverrideBody(BaseModel):
    kind: str                      # "album" 또는 "artist"
    artist: str = ""
    album: str = ""
    image: str                     # data:image/...;base64,... (브라우저가 줄여서 보낸다)


@app.post("/api/cover-override")
def cover_override_set(body: CoverOverrideBody):
    """커버/사진을 직접 지정한다. 자동 조회 결과보다 우선한다."""
    try:
        url = cover_overrides.set_override(body.kind, body.artist, body.album, body.image)
    except ValueError as e:
        return Response(content=str(e), status_code=400, media_type="text/plain")
    return {"url": url, "source": "manual"}


@app.delete("/api/cover-override")
def cover_override_clear(kind: str, artist: str = "", album: str = ""):
    """직접 지정한 커버를 지우고 자동 조회 결과로 되돌린다."""
    return {"removed": cover_overrides.clear_override(kind, artist, album)}


@app.get("/api/cover-file/{name}")
def cover_file(name: str):
    path = cover_overrides.file_path(name)
    if not path:
        return Response(content="없는 파일입니다.", status_code=404, media_type="text/plain")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/cover-missing")
def cover_missing(top: int = 300):
    """많이 들은 앨범 상위 top 개 중 커버를 못 찾은 앨범 목록과 점검 현황."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return audit_albums(df, min(max(10, top), 1000))


@app.post("/api/cover-check")
def cover_check(limit: int = 30, top: int = 300):
    """아직 조회하지 않은 앨범(재생 많은 순)을 limit 개까지 Last.fm 에서 조회해 누락 여부를 확인한다."""
    api_key = os.environ.get("LASTFM_API_KEY") or None      # 없어도 된다: MusicBrainz 에서 찾는다
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    return check_unchecked(df, api_key, min(max(1, limit), 100), min(max(10, top), 1000))


@app.get("/api/track-preview")
def track_preview(artist: str = "", track: str = "", album: str = ""):
    """곡의 30초 미리듣기 주소 (Deezer, 디스크 캐시). 못 찾으면 url 이 null. Replay 배경 음악이 쓴다."""
    return get_track_preview(artist, track, album)


@app.get("/api/artist-art")
def artist_art(artist: str = ""):
    """아티스트 사진 주소를 반환한다. 사용자가 직접 올린 사진이 있으면 그것을, 없으면 Deezer 검색(디스크 캐시)을 쓴다."""
    manual = cover_overrides.get_url("artist", artist)
    if manual:
        return {"url": manual, "cached": True, "source": "manual"}
    result = get_artist_art(artist)
    if result.get("url") or not artist or not env_config.artist_cover_fallback():
        return result
    # 사진이 없는 아티스트: 가장 많이 들은 앨범부터 커버를 찾아 대신 쓴다 (설정: 데이터 → 아티스트 사진 대체)
    key = os.environ.get("LASTFM_API_KEY") or None
    for album in artist_cover.top_albums(get_filtered_df(None, None), artist):
        manual_album = cover_overrides.get_url("album", artist, album)
        if manual_album:
            return {"url": manual_album, "cached": True, "source": "album"}
        alt = get_album_art(artist, album, key)
        if alt.get("url"):
            return {**alt, "source": "album"}
    return result


class ArtistCoverBody(BaseModel):
    enabled: bool


@app.post("/api/artist-cover-fallback")
def artist_cover_fallback_set(body: ArtistCoverBody):
    """사진이 없는 아티스트에 가장 많이 들은 앨범 커버를 대신 쓰는 설정을 켜고 끈다."""
    env_config.set_artist_cover_fallback(body.enabled)
    return {"artist_cover_fallback": env_config.artist_cover_fallback()}


@app.get("/api/discovery/summary")
def discovery_summary(start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    result = compute_discovery(df)
    return result


@app.get("/api/discovery/timeline")
def discovery_timeline(
    category: str = "track",
    limit: int = 50,
    start: str | None = None,
    end: str | None = None,
):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    results = get_discovery_timeline(df, category=category, limit=limit)
    return {"category": category, "results": results}

@app.get("/api/listening/daily")
def listening_daily(metric: str = "plays", start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["date"] = df["datetime_kst"].dt.strftime("%Y-%m-%d")

    daily_counts = _grouped(df, "date", metric)

    return {
        "metric": metric,
        "days": [
            {"date": date, "count": int(count) if metric != "time" else round(float(count), 1)}
            for date, count in daily_counts.items()
        ],
    }


@app.get("/api/listening/day")
def listening_day(date: str, start: str | None = None, end: str | None = None):
    """히트맵에서 특정 날짜를 클릭했을 때, 그날의 청취 기록 전체를 시간순으로 반환한다."""
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    df["datetime_utc"] = pd.to_datetime(df["utc_time"], utc=True, format="mixed")
    df["datetime_kst"] = df["datetime_utc"].dt.tz_convert(timeutil.tz_name())
    df["date"] = df["datetime_kst"].dt.strftime("%Y-%m-%d")

    day_df = df[df["date"] == date].sort_values("datetime_kst")
    # artist/album/track에 결측치(NaN)가 있으면 JSON으로 직렬화할 때
    # "Out of range float values are not JSON compliant: nan" 오류로 500이 남.
    # (애플 뮤직 유래 기록 중 아티스트를 못 찾은 몇몇 곡이 빈 값 -> NaN으로 읽힘)
    day_df = day_df.copy()
    day_df[["artist", "album", "track"]] = day_df[["artist", "album", "track"]].fillna("")

    tracks = [
        {
            "time": row["datetime_kst"].strftime("%H:%M"),
            "artist": row["artist"],
            "track": row["track"],
            "album": row["album"],
        }
        for _, row in day_df.iterrows()
    ]

    artist_counts = day_df["artist"].value_counts()

    return {
        "date": date,
        "total_plays": len(day_df),
        "unique_artists": unique_artists(day_df) if len(day_df) else 0,
        "unique_tracks": unique_count(day_df, "track") if len(day_df) else 0,
        "top_artists": [{"name": name, "count": int(count)} for name, count in artist_counts.head(5).items()],
        "tracks": tracks,
    }


@app.get("/api/ai-prompt")
def ai_prompt(start: str | None = None, end: str | None = None):
    df = get_filtered_df(start, end)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}

    if len(df) == 0:
        return {"error": "선택한 기간에 기록이 없어서 프롬프트를 만들 수 없어요."}      # 예전에는 빈 데이터에서 서버 오류(500)가 났다
    prompt_text = build_ai_prompt(df, history=get_filtered_df(None, None), year_lookup=_year_lookup)   # 처음 들은 것·이미 아는 아티스트는 전체 기록으로 판단
    return {"prompt": prompt_text}


@app.get("/api/me")
def me():
    """공유 이미지 머리글 등에 쓰는 Last.fm 사용자 이름 (없으면 null)."""
    return {"username": lastfm_username()}


@app.get("/api/report/style")
def report_style(start: str | None = None, end: str | None = None):
    """위쪽에서 고른 기간의 청취 스타일(취향 라벨) · 새로 만난 음악 · 연속 청취일. 새 아티스트 판정을 위해 기간 이전 기록까지 본다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        return build_range_report(df, start, end)
    except ValueError as e:
        return {"error": str(e)}


@app.get("/api/report-card")
def report_card(period: str = "month", anchor: str | None = None):
    """공유 이미지용 한 기간(week/month/year/all)의 요약·순위·시간대별 청취량. 날짜 필터는 적용하지 않는다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        return build_report_card(df, period, anchor, lastfm_username())
    except ValueError as e:
        return {"error": str(e)}


@app.get("/api/image-proxy")
def image_proxy(url: str):
    """커버 이미지를 canvas 에 그려 저장할 수 있게 CORS 가 열린 응답으로 중계한다 (허용된 이미지 호스트만)."""
    try:
        data, ctype = fetch_image(url)
    except ValueError as e:
        return Response(content=str(e), status_code=400, media_type="text/plain")
    except Exception:  # noqa: BLE001  (네트워크 오류 등)
        return Response(content="이미지를 가져오지 못했습니다.", status_code=502, media_type="text/plain")
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/ai-prompt/periods")
def ai_prompt_periods(period: str = "month"):
    """월간/주간/연간 프롬프트에서 고를 수 있는 기간 목록 (최신순)."""
    if period not in ("month", "week", "year"):
        return {"error": "period 는 month, week, year 중 하나여야 합니다."}
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    if len(df) == 0:
        return {"periods": []}
    return {"periods": list_periods(df, period)}


@app.get("/api/ai-prompt/period")
def ai_prompt_period(period: str = "month", anchor: str | None = None):
    """한 달(YYYY-MM) / 한 주(그 주의 아무 날짜 YYYY-MM-DD) / 한 해(YYYY) 기준 분석 프롬프트.
    anchor 를 생략하면 기록이 있는 가장 최근 기간. 날짜 필터는 적용하지 않는다."""
    df = get_filtered_df(None, None)
    if df is None:
        return {"error": "data 폴더에 csv 파일이 없습니다."}
    try:
        return build_period_prompt(df, period, anchor)
    except ValueError as e:
        return {"error": str(e)}
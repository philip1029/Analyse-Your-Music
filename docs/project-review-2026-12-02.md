# Analyse Your Music — 프로그램·코드 리뷰 (2026-12-02)

> 대상: `design/one-page-redesign` 브랜치 작업 트리 (커밋 `ffe9841` + 미커밋 변경). 요청서: `docs/project-review-prompt.md`
> 읽은 코드: `backend/app/main.py` 전체, `scripts/preprocess.py`·`normalize_artists.py`·`normalize_titles.py`·`csv_backup.py`·`callData.py` 전체, `detect_fake_scrobbles.py`·`fill_apple_gaps.py`·`dedupe_apple_twins.py`·`fill_local_plays.py`·`build_apple_sessions.py`·`fill_missing_artists.py`·`env_config.py`·`version_check.py`·`apple_files.py`·`keys.py`·`filters.py`·`title_merge.py`·`artist_merge.py`는 해당 부분, `App.tsx`는 새로고침 처리와 구조만.
> **부분 확인/확인 불가**: `Library.tsx`·`Race.tsx`·`Selection.tsx`·`Favorites.tsx`의 세부 동작, `recommend.py`·`favorites.py`·`selection.py`의 세부 로직. 이 부분에 대한 지적에는 `(추정)`을 붙였습니다.
> 실행한 것: `python -m unittest discover -s tests` → **403개 통과**. 데이터 파일은 읽거나 고치지 않았습니다.

---

## 0. 처리 현황 (2026-12-05 갱신)

> 상황 변화: Last.fm API 가 2026-12-01부터 Pro 전용이 되어(오류 33), 수집은 ListenBrainz(`scripts/fetch_listenbrainz.py`, source=B)로 옮겼다. 정리한 기록 45,761개는 ListenBrainz 에 올렸다 (`scripts/export_listenbrainz.py`).

| 항목 | 상태 | 어디 |
|---|---|---|
| callData 부분 실패·L 기준 시각·오류 코드·원자적 쓰기 | ✅ | `scripts/callData.py`, `tests/test_calldata.py` |
| 라이브러리에 없는 곡을 로그 규칙으로 지움 (일반화 치명) | ✅ 기본은 보류(`unknown_to_library`), `.env` `PREPROCESS_UNKNOWN_TRACKS=judge` 로 예전 동작 | `scripts/preprocess.py`, `detect_fake_scrobbles.CatalogIndex.knows` |
| 상태 파일 없으면 매번 "전처리 실패", `FROZEN_INIT_UTS` 개인 상수 | ✅ 자동 생성(그때까지는 처리 완료), 상수 제거 | `scripts/preprocess.py` |
| CORS `*`·CSRF·DNS 리바인딩 | ✅ 허용 출처만 CORS, 다른 사이트의 쓰기 요청 403, 낯선 Host 400 (`./start.command` 는 기본으로 사설 IP 허용, `--local` 이면 이 컴퓨터만) | `backend/app/security.py` |
| `USERNAME` 이 Windows 로그인 이름과 충돌 | ✅ `LASTFM_USERNAME` (옛 `USERNAME` 은 .env 에서만 읽고 저장 시 옮김) | `backend/app/env_config.py` |
| 서버·스크립트가 서로 다른 CSV 를 볼 수 있음 | ✅ 공용 규칙, 여러 개면 오류(`DATA_CSV` 로 지정) | `backend/app/data_file.py` |
| 쓰기 작업 사이 잠금 없음 | ✅ `data/scrobbles.lock` 공용 잠금 (스크립트 전체 + 서버의 직접 쓰기) | `scripts/csv_backup.data_lock` |
| pandas 폐지 예정 경고 (`dayofweek`, `fillna`) | ✅ | 백엔드 6개 파일 |
| Last.fm 에 기대는 곡 길이·태그·커버 → MusicBrainz 등으로 | ✅ ListenBrainz 매핑 → Last.fm → MusicBrainz 검색 / Cover Art Archive 순 | `backend/app/listenbrainz_meta.py`, `backend/app/musicbrainz.py`, `scripts/fill_from_listenbrainz.py` |
| 설정 화면에서 ListenBrainz 토큰·유저네임 입력 (`.env` 를 손으로 고치던 것) | ✅ 토큰은 저장 뒤 화면·응답에 다시 나오지 않고(설정됨/안 됨만), "토큰 확인" 버튼이 `validate-token` 으로 확인, 토큰 지우기 지원. 저장하면 서버를 다시 켜지 않아도 새로고침이 ListenBrainz 에서 받는다 | `backend/app/env_config.py`, `main.py`(`/api/config`, `/api/listenbrainz/validate`), `frontend/src/App.tsx`, `tests/test_env_config.py` |
| 시간대가 `Asia/Seoul`·KST 로 고정됨 (다른 시간대 사용자의 하루·요일·시간대 통계가 조용히 틀림) | ✅ `.env` `TIMEZONE`(없으면 이 컴퓨터의 시간대) 하나로 통일. 변환은 `timeutil.py` 한 곳, 프런트는 `/api/config` 의 시간대. **서울 기준 결과는 합성 데이터 115개 호출의 해시로 변경 전과 같음을 고정**, UTC·뉴욕에서는 달라짐을 대조 테스트로 확인. 서머타임 날(23·25시간)도 맞게 계산 | `backend/app/timeutil.py`, 분석 모듈 18개·`main.py`, 스크립트 7개, `frontend/src/tz.ts`·`dateInZone.ts`, `tests/test_timezone_golden.py`·`test_timeutil.py`·`test_timezone_scripts.py` |
| 회귀 안전망 (엔드포인트 스모크, 파이프라인 골든) | ✅ 55개 GET 엔드포인트를 빈·없음·700행·Apple 만 데이터로 순회(빈 기간 `ai-prompt` 500 두 곳 발견·수정), 합성 L+B+A+M 로 전처리→통일→이중 기록 정리 결과 고정. 정리 스크립트의 잠금이 진짜 `data/` 를 잡던 것도 수정 | `tests/test_endpoint_smoke.py`, `tests/test_pipeline_golden.py`, `tests/golden/pipeline.json`, `scripts/csv_backup.py` |
| 개인 규칙(`config/*.txt`)이 git 에 올라가 있고 앱이 직접 고침 | ✅ 사용자 규칙은 `data/rules/`(gitignore), 형식 설명·범용 기본값은 `config/defaults/`, 경로는 `rules.path()` 하나. 옮긴 파일을 바이트 단위로 검증. 옛 커밋 기록에서 지우는 것은 사용자 결정 대기 | `backend/app/rules.py`, `tests/test_rules.py`, `.gitignore` |
| 통일 후 키가 겹치면 전체가 멈춤 / 백업이 개수만으로 지워지고 같은 초에 덮어씀 / Apple 재생 수를 곡명만으로 셈 | ✅ 겹치는 행만 건너뛰고 보류 목록, 개수+기간(30일) 보관과 일련번호, 카탈로그가 확실히 다른 아티스트 곡이라고 아는 재생만 제외 | `scripts/normalize_*.py`, `scripts/csv_backup.py`, `scripts/detect_fake_scrobbles.py` |
| 파이프라인 기준값(`CLASH_TOLERANCE`, `CONTEXT_SECONDS`, `DURATION_TOLERANCE`, 이중 기록 창, Apple 세션 허용 오차, 로그 규칙 on/off 등)이 코드에 박혀 있음 | ✅ 13개를 `data/rules/pipeline.txt` 로 조정 가능(기본값은 옛 값 그대로, 범위 검사) | `backend/app/pipeline_settings.py`, `config/defaults/pipeline.txt`, `tests/test_pipeline_settings.py` |
| 보관함 XML 이름이 `전체.xml`(한국어 macOS)로 고정 / 재생 로그 필수 열이 없으면 조용히 0건 | ✅ 이름이 달라도 Tracks 가 든 .xml 을 찾고, 필수 열이 없으면 어떤 열인지 알리고 멈춤, 체크리스트에 이유 표시 | `backend/app/apple_inputs.py`, `scripts/preprocess.py`·`detect_fake_scrobbles.py`·`build_apple_sessions.py`·`fill_local_plays.py`·`fill_apple_gaps.py`, `tests/test_apple_inputs.py` |
| 첫 실행 마법사 | ⏳ | |
| `install-deps`·`debug/empty-album` 엔드포인트 제거 (설정 화면의 "의존 모듈 설치" 버튼 포함), `update-apply` 쓰기 보호 확인 | ✅ 두 엔드포인트와 `deps_install.py` 삭제. `update-apply` 는 POST 전용이고 다른 사이트·낯선 Host 요청은 핸들러 전에 막힌다는 걸 테스트로 고정 | `backend/app/main.py`, `frontend/src/App.tsx`, `tests/test_endpoint_protection.py` |
| `cache/invalidate-aliases` 정리 | ✅ 엔드포인트와 데이터 구역 버튼을 없애고 `scripts/invalidate_alias_cache.py` 로 옮김 (기본 dry-run, `--apply`, `--json`) | `backend/app/lastfm/client.py`, `scripts/invalidate_alias_cache.py`, `tests/test_invalidate_alias_cache.py` |
| 곡·앨범·아티스트 상세를 어디서나 같은 방법으로 열기 (기능 통합 S1·S2) | ✅ 공용 `openDetail`(React context) 하나, 상세는 오른쪽 서랍(폰은 전체 화면 시트), 주소 해시로 뒤로 가기·새로고침. 순위·Top·검색·추천·발견·다시 듣기·취향 태그 표에 더해 청취 스타일·연대별·레이스(일시정지 중)·Replay(서랍이 Replay 위에 뜸)·Did you know?(서버가 준 `refs`)에서도 열린다. 이정표 카드(숫자뿐)와 기록 정리 도구 안의 이름(S4 에서 옮길 때)은 제외 | `frontend/src/detail.tsx`·`DetailDrawer.tsx`·`DetailViews.tsx`, `StyleCard.tsx`·`DecadeCard.tsx`·`Race.tsx`·`ReplayStory.tsx`·`FunFactCard.tsx`, `backend/app/analysis/fun_facts.py`, `tests/test_fun_facts.py`, `docs/layout-restructure-plan.md` |
| 상세에 정보 더하기 + MusicBrainz 링크 (기능 통합 S3) | ✅ `/api/library/*` 에 필드만 추가: 올해·작년 재생과 순위, 가장 많이 들은 날, 다시 돌아온 시점, 요일·시간 분포, 출처, 장르 태그, 발매 연도, 앨범 길이·곡 비중·전곡 청취 하한. 캐시 읽기만(새 외부 호출 없음), 값이 없으면 칸을 숨김. 공용 `mbLink` 로 MusicBrainz 바로가기(MBID 캐시가 없어 지금은 검색). 같이 고침: 고유 아티스트 수가 빈 아티스트 때문에 요약 카드(1,485)와 이정표(1,486)에서 달랐음 → `keys.unique_artists` 로 통일 | `backend/app/analysis/detail_extra.py`·`library.py`·`keys.py`·`main.py`·`ai_prompt.py`, `frontend/src/MbLink.tsx`·`DetailViews.tsx`·`AlbumRegistry.tsx`, `tests/test_detail_extra.py`·`test_unique_artists.py`, `tests/golden/tz_seoul.json` |
| AI 프롬프트의 출처 문장·옛 Last.fm 표기, 빈 8절(발매연도), 추천이 이미 아는 아티스트와 겹침 | ✅ 출처는 A·L·B·M 모두, 데이터 신뢰도·발매 연대·이미 들어 본 아티스트 목록 추가, 짧은 기간은 5·6절 생략 (2026-12-06) | `backend/app/analysis/ai_prompt.py`, `ai_prompt_period.py`, `selection.py`, `tests/test_ai_prompt.py` |
| 기능 통합의 나머지(기록 정리·내보내기 통합, 요약 구역 정리), Apple-only(중점 C) | ⏳ | 남은 작업 목록·작업별 프롬프트: `docs/handoff.md`, `docs/layout-restructure-plan.md` |

---

## 1. 총평

규칙 기반·dry-run·백업·변경 기록이라는 데이터 안전 원칙은 스크립트 대부분에 일관되게 들어 있고, 테스트도 많습니다. 그런데 **가장 먼저 데이터가 들어오는 `scripts/callData.py`에는 이 원칙이 없습니다.** 중간 실패를 성공으로 처리하고, 원자적으로 쓰지 않으며, 마지막 기록 시각을 잘못 잡습니다. 그 결과 **조용하고 되돌릴 수 없는 기록 누락**이 생길 수 있습니다.
일반화 관점에서 가장 위험한 것은 가짜 스크로블 판정의 전제("iOS Last.fm 앱의 수동 스캔이 가짜를 만든다", "라이브러리에 없는 곡은 Apple 스트리밍 곡이다")입니다. 이 전제는 내 계정에서만 맞습니다. Spotify 같은 다른 스크로블러를 쓰는 사람의 **진짜 반복 청취를 지울 수 있습니다.**
Apple-only 지원은 재료(`build_apple_sessions.py`)는 충분하지만 "데이터 파일 하나·기준 소스 하나"라는 전제가 코드 곳곳에 박혀 있습니다. 그래서 **모드 개념과 파일 해석기부터** 만들어야 합니다.

### 가장 시급한 문제 TOP 5

1. **[치명] `callData.py` 페이지 도중 실패 시 기록이 영구히 빠짐**: Last.fm은 최신 기록부터 페이지로 줍니다. 그래서 중간 페이지에서 `break`하면 최신 일부만 저장됩니다. 그 뒤로는 `from = 최신 uts + 1`이라 **빠진 과거 페이지를 다시는 받지 않습니다.** 종료 코드는 0이라 화면에도 "업데이트 완료"로 뜹니다.
2. **[치명·일반화] `log:no_play` 규칙이 다른 사람의 진짜 반복 청취를 지움**: 라이브러리에 없는 곡을 "스트리밍 곡"으로 간주해(`detect_fake_scrobbles.py:148-153`) Apple 로그에 그날 재생이 없으면 삭제합니다. Spotify나 PC로 같은 곡을 연속 재생한 사용자의 기록이 지워집니다.
3. **[높음] 인증 없음 + `CORS *`**: 127.0.0.1로만 열어도 사용자가 브라우저로 여는 **아무 웹사이트**가 청취 기록 전체를 읽고, 병합·설정 변경·`git pull`·`pip install`을 부를 수 있습니다. 최신 Chrome의 로컬 네트워크 접근 허용 창이 일부를 막지만 모든 브라우저가 그렇지는 않습니다 `(추정)`.
4. **[높음] `USERNAME` 환경 변수 충돌 + 데이터 파일을 `glob` 첫 번째로 고름**: Windows에서는 OS의 `USERNAME`이 `.env` 값을 이깁니다(`load_dotenv` 기본이 `override=False`). 그러면 **다른 사람의 Last.fm 기록**을 새 CSV로 받을 수 있습니다. 그 뒤로는 서버(정렬 없는 `glob`)와 스크립트(`sorted`)가 **서로 다른 CSV**를 볼 수 있습니다.
5. **[높음] 쓰기 작업 사이에 공용 잠금이 없음**: 새로고침(외부 프로세스 5개)과 병합·빈 아티스트 채우기·되돌리기(서버 안 쓰기)가 같은 CSV를 각자 읽고 덮어씁니다. 원자적 쓰기는 "파일이 반쯤 깨지는 것"만 막습니다. "한쪽 변경이 사라지는 것"은 막지 못합니다.

---

## 2. 발견 사항 표

| 심각도 | 관점 | 위치 | 문제 | 근거 | 제안 수정 |
|---|---|---|---|---|---|
| 치명 | 정확성 | `scripts/callData.py:93-148` `fetch_scrobbles_since` | 페이지 요청 실패(`status != 200`, `"error"`, 예외) 시 `break`하고, 받은 것까지 저장한 뒤 종료 코드 0 | 최신순 페이지라 앞쪽(최신)만 저장됨. 다음 실행은 `from = max(uts)+1`(`:72`)이라 뒤쪽(과거) 페이지가 영원히 빠짐 | 모든 페이지를 받은 경우에만 저장하고, 실패하면 종료 코드 ≠0. 재시도(지수 백오프, Last.fm 오류 8/16/29) 추가. 또는 오래된 페이지부터 받고 페이지마다 커밋 |
| 치명 | 일반화·무결성 | `scripts/detect_fake_scrobbles.py:148-153` `is_noncatalog`, `preprocess.py:277-291` | 라이브러리에 없는 곡은 `False`(=Apple 스트리밍 곡)로 보고 로그 규칙을 적용. 그날 Apple 재생이 0이면 `log:no_play`로 런 전체를 삭제 | 다른 스크로블러(Spotify, 웹, PC)로 같은 곡을 연속 재생하면 간격이 곡 길이와 같고 Apple 로그에는 0회이므로 지워짐. L 행에는 "어느 앱이 보냈는지" 정보가 없음 | 모르는 곡은 `unverifiable`(삭제 안 함)로 뒤집기. "Apple 라이브러리에 카탈로그 곡으로 **있는** 곡"만 로그 규칙 대상. 로그 규칙 자체를 설정(`config/preprocess.txt`)으로 켜고 끄며, 새 사용자 기본값은 끔 |
| 높음 | 정확성 | `scripts/callData.py:22-43` | 마지막 시각을 **모든 행**(A·M 포함)의 최대 uts로 잡음 | `fill_apple_gaps`·`fill_local_plays`가 마지막 L 이후 시각의 A/M 행을 넣으면, 그 사이의 Last.fm 기록을 영영 받지 않음 | `source == "L"` 행만으로 최대 uts 계산. 회귀 테스트 추가 |
| 높음 | 견고성 | `scripts/callData.py:74-86` | 첫 요청이 Last.fm 오류(잘못된 키 10, 없는 사용자 6, 비공개 17)를 돌려줘도 `total=0`으로 읽혀 "새 데이터 없음"으로 정상 종료 | `data.get("recenttracks", {})`가 빈 dict → `total_tracks == 0` | `"error"` 키를 보고 종료 코드 ≠0과 사람이 읽을 메시지(키 확인/프로필 공개 설정) 출력 |
| 높음 | 무결성 | `scripts/callData.py:159` | `open(filename, "w")`로 직접 씀(비원자적), 백업 없음 | 쓰다가 죽으면 CSV가 잘림. 다른 스크립트는 모두 `write_csv_atomic` + 백업 사용 | `preprocess.write_csv_atomic` 재사용, `make_backup(..., "fetch")` |
| 높음 | 성능·견고성 | `main.py:687` `_run_fetch(..., 120)` + `callData.py:191-193` | 120초 타임아웃에 걸리면 받은 것을 **하나도 저장하지 않음**(저장은 마지막에 한 번) | 4.5만 행 = 225페이지. 50만 행 사용자는 첫 수집을 버튼으로 끝낼 수 없고 매번 처음부터 다시 받음 | 페이지 단위로 이어 받기(오래된 쪽부터 + 부분 저장) 또는 첫 수집은 시간 제한 없는 백그라운드 작업 + 진행률 |
| 높음 | 보안 | `main.py:62-67` | `allow_origins=["*"]`, 인증 없음 | 외부 웹페이지의 JS가 `fetch("http://127.0.0.1:8000/api/library/list")`로 기록을 읽고, `/api/config`·`/api/artist-merge`·`/api/update-apply`·`/api/install-deps`를 호출 가능(JSON 요청이라 preflight가 나가지만 `*`라 통과) | 허용 출처를 `http://localhost:5173`, `http://127.0.0.1:5173`(LAN 모드면 그 주소)으로 제한. 쓰기 API에는 실행할 때마다 만드는 토큰(헤더) 요구. `Host` 헤더 검사(DNS 리바인딩) |
| 높음 | 일반화 | `main.py:58`, `:679`, `:1420`, `env_config.py:76-79`, `callData.py:171` | 유저네임 키 이름이 `USERNAME`이고 `load_dotenv(override=False)` | Windows는 OS가 `USERNAME`(로그인 이름)을 이미 설정 → `.env` 값 무시. 설정 화면(`.env`를 직접 읽음)에는 맞는 이름이 보이는데 실제 수집은 다른 이름으로 함 | `LASTFM_USERNAME`으로 바꾸고, 옛 키는 한 번 옮겨 주기. `.env`는 `dotenv_values`로 읽어 명시적으로 사용 |
| 높음 | 무결성 | `main.py:105,108`(정렬 없음), `preprocess.py:97-99`(정렬), `callData.py:178`(유저네임으로 이름 생성) | 데이터 파일을 `*_scrobbles.csv` 중 "첫 번째"로 고름. 서버와 스크립트의 기준이 다름 | 유저네임을 바꾸거나 위 `USERNAME` 충돌로 파일이 2개가 되면, 서버가 보는 파일과 스크립트가 고치는 파일이 갈릴 수 있음 | 공용 해석기 `data_file.resolve()` 하나로 통일. 2개 이상이면 **오류로 멈추고** 설정(`DATA_CSV`)으로 고르게 함 |
| 높음 | 동시성 | `main.py:898`, `:938`, `:965`, `:1014`, `:1085`, `:1113`, `:1183` | 새로고침은 `refresh_progress`로만 막고, 병합·채우기·되돌리기는 진행 중인 새로고침을 확인하지 않음 | 두 흐름이 같은 CSV를 읽고 각자 `os.replace` → 늦게 쓴 쪽이 앞의 변경을 지움(lost update) | `data/scrobbles.lock`(fcntl/`portalocker`) 하나를 모든 쓰기 스크립트·엔드포인트가 잡게 함. 서버는 잡혀 있으면 "작업 중" 응답 |
| 높음 | 일반화 | `preprocess.py:85` `FROZEN_INIT_UTS = 2026-09-15`, `:359-366` | 내 계정의 감사 완료 시점이 상수로 박혀 있음. `--init-state`는 그때까지의 L을 "처리 완료"로 표시 | 새 사용자: 상태 파일이 없으면 새로고침마다 "전처리 실패"(`:369`). 만들면 과거 전체가 판정 없이 확정 처리됨. 2027년 사용자에게는 `2026-09-15 ~ Apple 로그 끝` 구간에만 로그 규칙이 적용되는 의미 없는 경계가 됨 | 상태 파일이 없으면 자동 생성(frozen = 데이터 첫 시각 − 1, 로그 규칙 꺼짐). 상수는 `config`로 빼거나 내 상태 파일에만 둠 |
| 보통 | 일반화 | `env_config.py:13`, `preprocess.py:323`, `fill_local_plays.py`, `build_apple_sessions.py` | 라이브러리 XML 이름이 `전체.xml`·`플레이리스트.xml`(한국어 로케일)로 고정 | 영어 macOS는 `Library.xml`, 일본어는 `ライブラリ.xml` 등 → 곡 길이·로컬 재생·아티스트 보강이 **조용히** 빠짐 | 이름 목록을 로케일별로 확장하고, 없으면 폴더 안 `.xml` 중 plist `Tracks` 키가 있는 파일을 찾기. 체크리스트 화면에 "XML을 찾지 못함"을 표시 |
| 보통 | 일반화 | 백엔드 22개 파일, `frontend/src/format.ts:39`, `filters.py:13-22` | 시간대가 `Asia/Seoul`/`KST`로 고정 | 미국 서부 사용자는 하루 경계가 17시간 어긋나 히트맵·요일·시간대·"오늘의 추천" 날짜가 모두 틀림(오류는 안 남) | `.env` `TIMEZONE`(기본: 시스템 시간대) + `app/timeutil.py` 한 곳에서만 변환. 프런트는 서버가 준 "오늘" 날짜 사용 |
| 보통 | 배포 | `version_check.py:169-195`, `git ls-files config` | 업데이트가 `git pull origin main`. 개인 규칙 파일(`config/*.txt` 9개)이 git에 있고 앱 UI가 그 파일을 고침 | 사용자가 병합하면 `config/artist_merge.txt`가 로컬에서 바뀜 → 다음 업데이트에서 내 규칙 변경과 충돌해 `pull` 실패. 반대로 충돌이 없으면 **내 규칙이 그 사람 데이터에 적용**됨. README는 ZIP 다운로드를 권하는데, ZIP에는 `.git`이 없어 업데이트 확인이 항상 실패 | `config/defaults/`(배포, 비어 있거나 범용)와 `data/rules/`(사용자, gitignore)로 분리하고 "기본 → 사용자" 순으로 읽기. `artist_canonical.txt`는 생성물이므로 `data/`로 |
| 보통 | 무결성 | `normalize_artists.py:181`, `normalize_titles.py:165` | 통일 후 키 `(uts, artist, track)`가 겹치면 `SystemExit`로 전체 중단 | 새로고침은 성공으로 끝나고 "아티스트 통일 실패"만 뜸 → 이후 **모든** 통일이 막힘(1건 때문에) | 겹치는 행만 건너뛰고 보류 목록(`*_pending.csv`)에 남기기 |
| 보통 | 무결성 | `csv_backup.py:22,54` | 종류별 백업 5개, 이름이 초 단위 | 새로고침이 바꾸는 단계(preprocess/artistnorm/titlenorm)는 자주 돌아서, 일주일 전 실수는 백업으로 되돌릴 수 없음. 같은 초에 같은 종류의 백업 2개를 만들면 덮어씀 | 개수 + 기간(예: 30일) 둘 다 기준으로. 이름에 밀리초나 일련번호 |
| 보통 | 성능 | `main.py:85-100`, `:341` 등 | 요청마다 `base.copy()`(전체 깊은 복사) + `pd.to_datetime(..., format="mixed")` 재파싱 | 한 화면에 수십 번 호출. 10배(45만 행)면 요청당 수백 ms~초 단위 `(추정)` | 기본 DataFrame에 `uts`→UTC/로컬 datetime, `date`, `hour`, `weekday` 열을 **한 번** 만들어 캐시하고, 읽기 전용으로 쓰도록 `copy()` 제거(열 추가는 `assign`) |
| 보통 | 계약 | `main.py` 전반, `App.tsx:1089` | 오류를 HTTP 200 + `{"error": ...}`로 돌려줌(일부만 404/400). 프런트가 `callData`의 **한국어 stdout**을 정규식(`/새로 추가된 곡: (\d+)개/`)으로 파싱 | 응답 형태가 엔드포인트마다 다르고, 문구를 바꾸면 새로고침 결과가 사라짐 | 오류는 4xx/5xx + `{"error": {"code", "message"}}`로 통일. `callData`도 `--json` 한 줄 결과(`added`, `pages`, `errors`)를 내기 |
| 보통 | 보안 | `main.py:181` `/api/install-deps`, `:132` `/api/update-apply`, `:864` `/api/debug/empty-album` | 화면에서 `pip install`·`npm install`·`git pull`, 디버그용 원본 덤프 | CORS 문제와 겹치면 외부에서 부를 수 있음. `start.command`가 이미 설치를 담당 | `install-deps`·`debug` 제거. `update-apply`는 토큰 필수 + 로컬 출처만 |
| 보통 | 일반화 | `ai_prompt_period.py:234-235`, `title_merge.py:31-32,192-193,235-236`, `artist_merge.py:26-27` | 출처 표시와 짝짓기 화면이 A/L 두 값만 가정 | M 행은 합계에만 들어가고 표시에서 사라짐. L이 0이면 짝짓기 화면 오른쪽이 항상 비어 기능이 무의미 | `source`별 개수를 dict 그대로 넘기고 화면이 있는 값만 그리기. "기준 소스" 개념(아래 Apple-only 계획)으로 좌우를 나누기 |
| 보통 | 정확성 | `detect_fake_scrobbles.py:200` | Apple 재생 수를 **곡명만**으로 셈 | "Intro" 같은 흔한 제목은 다른 아티스트의 재생이 근거로 잡힘(삭제가 **덜** 되는 쪽이라 안전하지만 판정이 부정확) | `(정규화 아티스트, 곡명)` 우선, 아티스트가 비었을 때만 곡명 |
| 낮음 | 견고성 | `keys.py:104` | `fillna("")`를 float64 열에 호출 → `Pandas4Warning`: 다음 판에서 **예외** | 테스트 실행 중 경고 확인 | `.astype("string").fillna("")` 또는 `astype(object)` 후 채우기 |
| 낮음 | 유지보수 | `main.py:362`, `fun_facts.py:100,346`, `ai_prompt.py:73`, `ai_prompt_period.py:44,383`, `selection.py:209` | `dt.dayofweek`/`dt.weekday` 폐지 예고 | 테스트 실행 중 경고 확인 | `dt.day_of_week`로 일괄 교체. CI에서 `-W error::Pandas4Warning` |
| 낮음 | 유지보수 | `build_apple_sessions.py:38-44` | 독스트링 한글이 깨져 있음("행뫌", "정밬", "두 즰보 인념 모두 만걱하면") | 인코딩 손상 | 문장 복구 |
| 낮음 | 일반화 | `fill_missing_artists.py:53` | `"아티스트 - 곡명"`을 첫 `" - "`에서 나눔 | 이름에 ` - `가 든 아티스트는 잘못 나뉨 | 같은 곡명이 라이브러리·컨테이너에 있으면 그쪽 아티스트로 교차 확인하고, 아니면 보류 |
| 낮음 | 정확성 | `keys.py:7` `_CREDIT_SPLIT` | `and`/`with`/`,`로 크레딧을 나눠 구성 요소가 하나라도 같으면 같은 묶음 | 같은 제목("Intro", "Untitled")을 낸 "X & Y"와 "Y"(멤버 솔로)가 한 곡으로 합쳐질 수 있음 `(추정)` | 공유 구성 요소가 묶음의 **다수 행**을 설명할 때만 합치거나, `and`/`with`는 나누지 않기 |
| 낮음 | 프런트 | `App.tsx:656-1842` | `App` 한 컴포넌트에 `useState` 53개, 새로고침 후 `window.location.reload()` | 결과 메시지가 1~4초 뒤 사라짐. 상태가 흩어져 있음 | 구역별 컴포넌트 + 데이터 훅(`useSection("listening")`)으로 나누고, 새로고침 뒤에는 데이터만 다시 받기. 결과는 토스트/기록으로 남기기 |

---

## 3. 데이터가 손상될 수 있는 시나리오

### 3-A. 다른 사람 데이터에서 진짜 기록이 지워지거나 잘못 합쳐지는 경우 (먼저)

1. **Spotify 반복 청취 삭제** (`log:no_play`)
   재현: Last.fm 스크로블러로 Spotify를 쓰고 Apple 내보내기도 설정한 사용자가 → Spotify로 3분 20초짜리 곡을 3번 연속 재생(간격 200초 = 곡 길이) → 그 곡은 Apple 라이브러리에 없음 → `is_noncatalog`가 False → 그날 Apple 재생 0 → 새로고침 때 `preprocess --apply`가 3행을 모두 지움. 제거 기록(`preprocess_removed.csv`)에는 남지만 화면에서는 알 수 없음.
   막기: 모르는 곡은 판정 보류. 로그 규칙은 "Last.fm iOS 앱 수동 스캔 사용자"에게만 켬(설정). 지운 행 수를 새로고침 결과에 "되돌리기" 링크와 함께 보여 주기.
2. **Last.fm 기록 영구 누락** (`callData`의 페이지 실패)
   재현: 오랜만에 새로고침해 새 기록이 10페이지 → 4페이지에서 Last.fm 500/오류 29(속도 제한) → 1~3페이지(최신)만 저장, 종료 코드 0 → 다음 새로고침 `from`이 최신 시각 → 4~10페이지 분량은 다시 받지 않음.
   막기: 모두 받았을 때만 저장 + 재시도. 저장 후 `user.getrecenttracks`의 `total`과 받은 행 수를 비교해 다르면 경고.
3. **A/M 행 때문에 Last.fm 기록 건너뜀**
   재현: 일주일 새로고침을 안 함 → Apple 내보내기를 받아 `fill_apple_gaps --apply`(마지막 L 이후의 A 행 추가) → 새로고침 → `from = max(A)+1` → 그 일주일의 L 기록이 빠짐.
   막기: L 행 기준 최대 uts.
4. **다른 계정 기록을 받아 섞음** (Windows `USERNAME`)
   재현: Windows 사용자 → OS `USERNAME=john` → `john_scrobbles.csv` 생성 → 서버는 `glob` 순서에 따라 어느 파일이든 읽고, 정리 스크립트는 사전순 첫 파일을 고침.
   막기: 키 이름 변경 + 파일 해석기 단일화 + 파일 2개면 정지.
5. **개인 병합 규칙이 남의 데이터에 적용**
   재현: 내 `config/artist_merge.txt`에 "A → B"가 있고 다른 사용자 데이터에 우연히 두 이름이 다 있음 → 새로고침마다 `normalize_artists`가 A를 B로 바꿈. 대부분은 "같은 아티스트의 다른 표기"라 맞겠지만, 사용자가 의도하지 않은 변경입니다.
   막기: 배포 기본 규칙은 비우거나 범용만 남기고, 사용자 규칙 파일은 `data/` 아래(gitignore)에 두기.
6. **동시 쓰기로 변경이 사라짐**
   재현: 새로고침이 `normalize_titles`를 돌리는 동안(최대 120초) 다른 탭에서 "아티스트 병합" → 병합 결과를 늦게 쓴 쪽이 덮음.
   막기: 공용 파일 잠금.

### 3-B. 그 밖에 깨질 수 있는 경우

7. `callData` 쓰기 도중 종료(전원, 강제 종료) → CSV가 잘림(원자적 쓰기가 아님, 백업 없음).
8. `normalize_*`의 키 충돌 1건 → 이후 표기 통일이 계속 실패(새로고침은 "성공"). 데이터는 안전하지만 표기 갈림이 쌓입니다.
9. 백업 5개 회전 → 오래전 잘못된 자동 변경은 백업으로 복구할 수 없음(로그 CSV로 손으로 되돌려야 함).

---

## 3-2. 기능 정리표 (중점 A)

| 기능 | 판정 | 이유 | 통합·변경 방법 |
|---|---|---|---|
| 핵심 수치 카드(증감·미니 막대) | 유지 | 첫 화면의 핵심 | — |
| 문장형 해설 + 수치 칩 | 통합 | 카드와 같은 숫자를 다시 말함 | 카드 아래 한 줄 해설로 합침 |
| Did you know? | 숨김 | 재미 요소, 24종 규칙 유지비 | 요약 끝에 접힌 카드 1장 |
| 다음 이정표 | 통합 | 카드 숫자의 보조 정보 | 해당 카드의 작은 글씨("1만 회까지 312회, 약 9일") |
| 연말 리플레이 스토리 | 유지(시즌 노출) | 공유 가치가 큼 | 12월~1월에만 요약 맨 위, 평소엔 메뉴 |
| 공유 이미지(요약·Top·앨범·곡·시계) | 통합 | 버튼이 구역마다 흩어짐 | "공유" 하나 → 종류 선택 |
| 오늘의 추천 앨범 | 통합 | 발견의 "다시 들을 만한 것"과 기준이 겹침 | 하나의 "다시 듣기·추천" 카드로 합침. 다시 들어볼 앨범 기준을 한 모듈로 |
| 시간대·요일·월·연 분포, 히트맵·하루 상세 | 유지 | 청취 구역의 본체 | — |
| 청취 시간 추정 | 유지 | 곡 길이를 아는 비율(coverage)을 함께 표시 | "추정" 표시 + 커버리지 % |
| 순위 목록·상세 페이지 | 유지 | 음악 구역의 본체 | — |
| 꾸준함·몰림 지표 | 통합 | 순위 목록 정렬에 이미 있음 | `/api/music/consistency`를 `library/list`의 정렬 옵션으로 흡수 |
| 좋아요(♥) | 유지 | 개인 큐레이션 | 가져오기 스크립트는 데이터 구역 고급 메뉴로 |
| 연대별 음악 + 연도 직접 입력 | 유지 | 편집은 고급 메뉴로 | — |
| 정리 도구(병합·이름 바꾸기·제목 병합·아티스트 누락·커버 누락) | 통합 | 진입 경로가 여러 곳 | 데이터 구역의 "기록 정리" 한 화면, 탭 5개. 상세 페이지에서는 그 화면으로 연결만 |
| RateYourMusic 링크 | 유지 | 유지비 거의 없음 | — |
| ⌘K 통합 검색 | 유지 | 탐색 핵심 | — |
| 최근 처음 들은 타임라인 | 유지 | 발견 구역의 본체 | — |
| 다시 들을 만한 것 | 통합 | 위 추천과 합침 | — |
| 장르 분포·월별 변화 | 유지 | 단, Last.fm 키가 필요하므로 없으면 구역째 숨김 | — |
| 비교 월 겹쳐 보기 | 숨김 | 고급 분석 | 장르 차트의 "비교" 토글 |
| 언어·지역권 트렌드 | 유지 | 한국어·일본어·영어가 섞인 취향에 특히 유효 | — |
| 급상승·급하락·이탈 | 유지 | — | — |
| 다양성 지표 | 제거 또는 교체 | 지난 검토에서 정규화 엔트로피가 0.73~0.81로 거의 변하지 않음 | "유효 아티스트 수"로 바꾸거나 제거 |
| 레이스 + 영상 저장 | 유지(영상은 부가) | MediaRecorder 대체 경로 유지비 | WebCodecs가 없으면 "이 브라우저는 영상 저장 미지원"으로 단순화 `(추정)` |
| 스크로블 검증 | 숨김 | 개발자용 | 고급 메뉴 |
| AI 프롬프트(전체/기간/선택) + 선택 CSV 내보내기 | 통합 | 4가지가 "범위 × 형식"의 조합일 뿐 | "내보내기" 하나: 범위(전체/기간/선택) × 형식(CSV/프롬프트) |
| 설정·Apple 파일 안내·가져오기 | 유지 | 첫 사용 흐름의 핵심 | 첫 실행 마법사로 묶기 |
| 새 버전 확인 | 유지 | ZIP 사용자는 동작하지 않으므로 그때는 릴리스 페이지 링크 | — |
| `/api/install-deps`, `/api/debug/empty-album`, `/api/cache/invalidate-aliases` | 제거/숨김 | 사용자 기능이 아님 | 제거하거나 CLI로 |

**사용 편의성을 해치는 곳**
- **새로고침 결과가 사라짐**: `App.tsx:1122`에서 1~4초 뒤 페이지 전체를 다시 불러옴. "가짜 의심 N행 정리" 같은 중요한 결과를 읽을 시간이 없고, 다시 볼 곳도 없음 → 결과를 "최근 작업" 목록에 남기기.
- **자동 삭제에 경고나 되돌리기가 없음**: 새로고침이 `preprocess --apply`를 자동으로 돌려 행을 지우지만 화면에는 숫자만 나옴 → 지운 행 목록 보기와 "되살리기" 버튼.
- **첫 사용자가 길을 잃는 곳**: `.env` 수동 작성(README 2단계)과 화면 설정이 중복됨. `--init-state`는 README 중간에 묻혀 있고, 안 하면 새로고침마다 "전처리 실패"가 뜸. CSV가 없을 때 모든 구역이 "data 폴더에 csv 파일이 없습니다"를 반복 `(추정)` → 데이터가 없으면 첫 실행 마법사만 보여 주기.
- **같은 이름의 버튼이 여럿**: 공유 이미지 버튼 여러 종, 프롬프트 3종, 병합 계열 3종.
- **확인 창**: `confirm()`이 병합 계열 3개 파일에만 있음. 커버 지정 해제·좋아요 일괄 가져오기 등에는 없음 `(추정)`.

---

## 3-3. 일반화 점검표 (중점 B)

| 사용자 유형 | 어디서 깨지거나 조용히 틀리나 | 위치 | 심각도 | 고치는 방법 |
|---|---|---|---|---|
| ① Last.fm만 | 상태 파일이 없어 새로고침마다 "전처리 실패". `--init-state`를 하면 과거 전체가 판정 없이 확정 처리됨. 큰 계정은 첫 수집이 120초 타임아웃에 걸림 | `preprocess.py:367-369, 85, 362`, `main.py:687` | 높음 | 상태 자동 생성, 첫 수집은 이어 받기 가능한 백그라운드 작업 |
| ② Last.fm + 영어 로케일 Apple | `Library.xml`을 못 찾아 곡 길이·로컬 재생·아티스트 보강이 조용히 빠짐. **다른 스크로블러를 같이 쓰면 진짜 반복 청취 삭제** | `env_config.py:13`, `detect_fake_scrobbles.py:148-153` | 치명 | 모르는 곡 판정 보류, XML 탐지 일반화 |
| ③ 일본어 로케일 Apple | ②와 같음(`ライブラリ.xml`). Play Activity의 열 이름은 영어로 같다고 보지만 확인 필요 `(추정)`. 열이 없으면 `row.get()`이 `None`이라 **조용히 0건** | `detect_fake_scrobbles.py:189-221`, `build_apple_sessions.py` | 보통 | 필수 열 검사 → 없으면 "이 파일 형식은 지원하지 않습니다"로 정지 |
| ④ 기록 500행 | 꾸준함(`min_months=12`)·추천·레이스가 비거나 어색함. 오류는 아님 `(추정)` | `main.py:491-492`, `recommend.py` | 낮음 | 구역마다 "데이터가 더 쌓이면 보입니다" 빈 상태 |
| ⑤ 기록 50만 행 | 첫 수집 2,500페이지가 120초 타임아웃에 걸려 **아무것도 저장되지 않음**. 요청마다 전체 복사·날짜 재파싱. 스크립트가 행 전체를 dict로 읽음(메모리 수백 MB) `(추정)` | `main.py:687, 85-100`, `callData.py:191`, `preprocess.py:102-107` | 높음 | 부분 저장 + 이어 받기, 파생 열 캐시, Parquet 캐시(선택) |
| ⑥ 미국 서부 시간대 | 하루·요일·시간대가 KST 기준이라 모든 분포가 어긋남(오류 없음 = 조용히 틀림) | 22개 파일, `format.ts:39` | 보통 | `TIMEZONE` 설정 하나 |
| ⑦ Windows | `start.command` 실행 불가. **`USERNAME` 충돌로 다른 사람 기록 수집**. `ipconfig getifaddr`·`open`은 macOS 전용 | `start.command`, `main.py:679` | 높음 | `LASTFM_USERNAME`. 공식 지원은 macOS로 명시하거나 `start.py`(크로스플랫폼) 추가 |
| ⑧ 비공개 Last.fm 프로필 | 오류 17을 "새 데이터 없음"으로 처리 → "업데이트 완료"인데 빈 데이터 | `callData.py:74-86` | 높음 | 오류 코드별 메시지 |
| ⑨ 유저네임 변경 | 새 CSV가 생기고 서버·스크립트가 다른 파일을 볼 수 있음 | `main.py:105`, `preprocess.py:97` | 높음 | 파일 해석기 단일화 |
| ⑩ ZIP으로 받은 사용자 | `.git`이 없어 업데이트 확인·적용이 영원히 `checked: False` | `version_check.py:123-127` | 낮음 | ZIP이면 GitHub 릴리스 API로 버전만 비교하고 다운로드 링크 안내 |

**설정으로 빼야 할 값**: `FROZEN_INIT_UTS`, `CLASH_TOLERANCE`(3초), `DURATION_TOLERANCE`(±2초), `CONTEXT_SECONDS`, 로그 규칙 on/off, `dedupe_apple_twins` `--max-gap`(120초), `fill_apple_gaps`의 `covered_*` 창(−10분~+15분), 세션 인정 기준(50%/240초 — Last.fm 규칙이라 상수로 둬도 됨), `_run_fetch` 타임아웃, 백업 보관 기간. → `config/pipeline.txt` 하나에 `키 = 값` 형식으로 모으고, 스크립트는 기본값 + 파일 값 순으로 읽기.

**첫 데이터 정리 안전장치 평가**: dry-run·백업·로그·restore는 **스크립트를 직접 돌릴 때만** 충분합니다. 앱 버튼은 dry-run 없이 `--apply`를 바로 실행하고(`main.py:701,722,744`), 결과를 미리 보는 단계가 없습니다. 첫 새로고침만이라도 "미리보기 → 적용" 2단계로 하고, 새 사용자는 로그 규칙을 기본으로 끄기를 권합니다.

---

## 3-4. Apple-only 도입 계획 (중점 C)

### 핵심 설계

- **기준 소스(authority)** 개념을 도입합니다: `.env`의 `PRIMARY_SOURCE=lastfm|apple`. 값이 없으면 `lastfm`이므로 **기존 사용자 동작은 그대로**입니다.
- 모든 분기는 **새 공용 모듈 `scripts/pipeline_mode.py`**(또는 `backend/app/mode.py`) 한 곳에서 읽고, 스크립트마다 `if mode == "apple"`을 흩지 않습니다.
- 데이터 파일은 **한 개**로 유지하고(`data/<이름>_scrobbles.csv`) 공용 해석기로 찾습니다. Apple-only는 `data/apple_scrobbles.csv`. 나중에 Last.fm을 연결해도 **같은 파일**에 합칩니다.

### 단계

| 단계 | 만들거나 바꿀 것 | 위치(파일) | 기존 사용자 영향 | 검증 방법 |
|---|---|---|---|---|
| 0 | (기존 버그 수정 겸) 공용 데이터 파일 해석기, `callData`를 L 기준 최대 uts·원자적 쓰기·부분 실패 시 종료 코드 ≠0·`--json` 결과로 | `scripts/data_file.py`(신규), `callData.py`, `main.py:103-108`, `preprocess.py:97` | 있음(버그 수정). 정상 흐름의 결과는 같음 | 합성 CSV: 파일 2개 → 오류. A 행이 L보다 늦을 때 `from`이 마지막 L+1. 가짜 Last.fm 서버(`requests` 목)로 3페이지 중 2번째 실패 → 파일 변경 없음 + 종료 코드 1 |
| 1 | 모드 설정과 읽기 | `env_config.py`, `/api/config`, `pipeline_mode.py` | 없음(기본 `lastfm`) | 모드가 없는 `.env`로 기존 테스트 전체 통과 + `get_mode()` 단위 테스트 |
| 2 | **첫 데이터 생성 진입점** `scripts/import_apple.py`: `build_apple_sessions`의 세션 생성·아티스트 보강을 함수로 빼서 재사용 → `source="A"` 행 생성. dry-run 기본, `--apply` 시 백업 + `data/apple_import_ledger.csv`(가져온 세션 ID) | `build_apple_sessions.py`(함수화), `import_apple.py`(신규) | 없음 | 합성 Play Activity(PLAY_START/END/LYRIC_DISPLAY 섞음, 조각난 재생, 오프라인 지연) → 기대 세션 수. LYRIC_DISPLAY가 재생을 늘리지 않음 |
| 3 | **Apple 단독 진짜 청취 규칙**(아래 "정리 규칙"), 임계값은 `config/pipeline.txt` | `import_apple.py` | 없음 | 규칙별 합성 케이스 + 같은 입력 2회 → 같은 출력(결정성) |
| 4 | **증분 가져오기**: 세션 ID = `sha1(원본 Song Name | 원본 Container/Album | 첫 PLAY_END 조각의 Event Start Timestamp)`. 원장에 있는 ID는 건너뜀(나중에 지우거나 이름을 바꾼 행도 되살아나지 않음). 로그 끝 시각 워터마크도 저장 | `import_apple.py`, `data/apple_import_ledger.csv` | 없음 | 겹치는 두 내보내기(1~6월, 4~9월)를 차례로 가져오기 → 중복 0. 가져온 뒤 병합·삭제한 행이 재가져오기 후 다시 생기지 않음 |
| 5 | **파이프라인 분기**: `preprocess`는 L 행이 0이거나 모드가 apple이면 `{"skipped": "no_lastfm_rows"}`로 성공 종료(상태 파일 불필요). `normalize_*`는 `authority` 인자: lastfm은 지금처럼 L 개수, apple은 **라이브러리 표기 > 전체 빈도 > 사전순**. `fill_apple_gaps`는 apple 모드에서 비활성(가져오기가 대신함). `dedupe_apple_twins`는 L이 없으면 변경 0 | `preprocess.py:354-369`, `normalize_artists.py:95-118`, `normalize_titles.py:84-107`, `fill_apple_gaps.py:197-198` | 없음(lastfm 경로는 그대로) | **회귀 골든 테스트**: 합성 L+A+M CSV로 lastfm 모드 전체 파이프라인(전처리→통일)을 돌린 결과의 해시를 고정. 변경 전후 같아야 함. apple 모드 단위 테스트 |
| 6 | **새로고침 버튼 분기**: apple 모드에서는 "새 Apple 내보내기 가져오기"(폴더 선택 → 미리보기 → 적용). 첫 실행 화면에 "Last.fm으로 시작 / Apple 기록으로 시작" | `main.py:660-760`(새 `/api/apple/import/preview`, `/apply`), `App.tsx` | 없음 | 백엔드 엔드포인트 테스트(합성 폴더), 프런트는 수동 확인 |
| 7 | **표시 정리**: 출처 집계를 dict로 일반화하고 L=0이면 숨김. 짝짓기 화면 좌우를 "기준 소스 / 그 밖"으로. AI 프롬프트의 출처 문장. Last.fm 키가 없을 때 장르 구역 숨김. 커버는 Last.fm 키가 필요하므로(`main.py:1255-1258`) Deezer/iTunes 검색으로 대체하거나 "커버 없음" | `title_merge.py`, `artist_merge.py`, `ai_prompt_period.py:234`, `main.py:1249` | 표시만 약간(M 행 개수가 보이게 됨) | 기존 테스트 + L=0 합성 데이터로 각 엔드포인트가 오류 없이 응답하는지 일괄 스모크 테스트(엔드포인트 80개를 `TestClient`로 순회) |
| 8 | **나중에 Last.fm 연결**: 마법사가 Last.fm 전체 기록을 **임시 파일**로 받음 → `dedupe_apple_twins` dry-run 결과를 보여 줌(A/L 쌍, 기본 120초) → 적용 시 A 쌍 삭제 + L 추가 → 모드를 lastfm으로 → `preprocess` 상태 생성(frozen = 연결 시점, 로그 규칙 끔). 이후 Apple 행은 보조로 | `scripts/link_lastfm.py`(신규) | 없음 | 합성: A만 있는 6개월 + 겹치는 L 3개월 → 겹침 구간 이중 계산 0, A만 있는 구간 유지 |

### Apple 단독 정리 규칙 (결정적, AI 없음)

1. `PLAY_END` 조각만 사용하고 위치·시간이 이어지는 조각은 합침(기존 `POS_TOL_MS`·`TIME_GAP_TOL_SEC`).
2. 세션 재생 시간 ≥ min(곡 길이 × 50%, 240초)일 때만 청취(Last.fm 규칙과 같게).
3. 같은 곡·같은 시작 시각에 앨범 표기만 다른 세션은 하나로(`fill_apple_gaps`의 `duplicate_session` 재사용).
4. 서로 다른 곡이 같은 시간에 겹치면 둘 다 넣되 **보류 보고**(다른 기기 동시 재생일 수 있음). 지우지 않음.
5. 같은 곡이 간격 = 곡 길이(±2초)로 반복되더라도 Apple 단독에서는 **지우지 않음**. `PLAY_END`의 재생 시간은 실제 측정값이므로, 반복은 진짜 반복 재생일 가능성이 큼. "과거 구간 가짜 반복"이 실제로 어떤 모양이었는지 확인한 뒤(질문 3) 그 지문만 보류 규칙으로 추가.
6. 내보내기에 `End Reason Type`이 있으면(예: 건너뛰기) 참고 열로 저장만 하고 판정에는 쓰지 않음 `(추정: 열 존재 여부 확인 필요)`.
7. 필수 열(`Event Type`, `Event Start Timestamp`, `Song Name`, `Play Duration Milliseconds`, `Media Duration In Milliseconds`)이 없으면 **즉시 정지**하고 어떤 열이 없는지 표시.

**표기 기준(Apple-only)**: ① `Apple Music Library Tracks.json`의 표기(사용자가 보관함에 둔 정식 표기) → ② 데이터 안에서 가장 많이 쓰인 표기 → ③ 사전순. 아티스트가 빈 행은 `Container Details`·`Library Tracks`·`Daily Tracks` 순으로 채우고, 끝까지 모르면 **"(아티스트 미상)"으로 남기고 화면에서 비율을 표시**합니다(추측 금지 원칙 유지).

### 가장 위험한 가정 3가지

1. **Play Activity의 열 이름·시각 형식이 로케일·내보내기 버전과 관계없이 같다.** 틀리면 `row.get()`이 `None`이 되어 **0건이 조용히 만들어집니다.** → 필수 열 검사로 막기.
2. **`PLAY_END`가 모든 실제 재생을 담는다.** 오프라인·다른 기기·HomePod·CarPlay 재생이 빠지거나 늦게 들어올 수 있고, Last.fm 교차 검증이 없으면 확인할 방법이 없습니다.
3. **Apple-only 사용자에게 아티스트 보강 파일이 있다.** 스트리밍만 쓰는 사용자는 라이브러리가 작아 "아티스트 미상" 비율이 클 수 있고, 그러면 아티스트 기반 화면(Top 아티스트·장르·레이스)이 크게 틀어집니다.

### Apple 로그만으로는 원리적으로 알 수 없는 것 (화면에서 숨기거나 "정보 부족" 표시)

- Apple Music 밖에서 들은 것(Spotify, 유튜브, 음반, 라디오) → "Apple Music 재생만 집계" 배지.
- 로컬 파일(내 mp3)의 개별 재생 시각 → M 추정 행은 시간대·요일 차트에서 빼거나 "추정 포함" 표시.
- `Play History Daily Tracks.csv`만 있을 때: **재생 시각**(일 단위 집계) → 시간대·시계·하루 상세·레이스(일 단위 이하)·"N시에 가장 많이 듣는다" 같은 재미 사실을 숨김. 일별 히트맵·월별 추이는 가능.
- 내보내기 보관 기간 이전, 구독 이전의 재생.
- 스트리밍만 한 곡의 아티스트(보강 파일에 없으면).
- 장르 태그·앨범 커버(Last.fm API 키가 없으면). 단, 키는 Last.fm 계정만 있으면 발급되므로 "선택: 키만 넣으면 장르·커버가 켜짐"으로 안내.

---

## 4. 잘 설계된 부분 (유지할 것)

1. **스크립트의 데이터 안전 규약**: dry-run 기본, `--apply` 때만 쓰기, `.gz` 백업, 행 단위 변경 로그, `os.replace` 원자적 쓰기, 바꿀 게 없으면 아무것도 쓰지 않기(`normalize_*`). 이 규약을 `callData.py`와 서버 안 쓰기에도 그대로 넓히면 됩니다.
2. **`preprocess`의 근거 강도 구분과 보류(pending) 범주**: "강한 근거만 삭제, 나머지는 보고", 확정/잠정 워터마크, 새 로그가 오면 잠정 삭제를 되살려 재판정하는 구조는 좋습니다. 문제는 근거의 **전제**(위 2번)이지 구조가 아닙니다.
3. **`keys.resolve_all`의 묶음 정책과 합성 데이터 테스트 403개**: "같은 이름 다른 아티스트는 분리, 크레딧 표기 차이는 묶음"을 한 함수에 모으고 테스트로 고정했습니다. Apple-only 회귀 테스트도 이 방식으로 쌓으면 됩니다.

---

## 5. 단계별 개선 로드맵

**이번 주**
- `callData.py`: L 기준 최대 uts, 전 페이지 성공 시에만 저장, 재시도, 오류 코드 처리, 원자적 쓰기 + 백업, `--json` 결과(+ 프런트 정규식 제거).
- `detect_fake_scrobbles.is_noncatalog`: 라이브러리에 없는 곡은 판정 보류.
- CORS 출처 제한 + `install-deps`·`debug` 엔드포인트 제거.
- `keys.py:104` `fillna` 수정, `dt.day_of_week` 일괄 교체.

**배포 전에 반드시**
- `USERNAME` → `LASTFM_USERNAME`(옮겨 주기 포함), 공용 데이터 파일 해석기.
- 쓰기 작업 공용 파일 잠금.
- `preprocess` 상태 자동 생성 + 새 사용자 로그 규칙 기본 끔 + `FROZEN_INIT_UTS`를 코드에서 빼기.
- 개인 규칙 분리(`config/defaults/` vs `data/rules/`), `artist_canonical.txt`는 `data/`로.
- 시간대 설정, 라이브러리 XML 이름 일반화, Apple 파일 필수 열 검사.
- 첫 수집을 이어 받기 가능한 백그라운드 작업으로.
- 첫 실행 마법사(키 → 첫 수집 → 첫 정리 미리보기).
- 위 단계 5의 **골든 회귀 테스트**와 엔드포인트 스모크 테스트(L=0, 500행, 빈 CSV).

**나중에**
- Apple-only 단계 1~8.
- 기능 통합(내보내기 하나, 공유 하나, 기록 정리 하나, 추천과 다시 듣기 합치기).
- `main.py`를 라우터별로 분리(`routers/listening.py`, `music.py`, `cleanup.py`, `refresh.py`, `settings.py`), `App.tsx`를 구역 컴포넌트 + 데이터 훅으로 분리.
- 파생 열 캐시(필요하면 Parquet), 서브프로세스 대신 함수 호출 + 작업 큐(진행률은 지금처럼).
- 다국어(i18n) 구조, Windows용 `start.py`.

---

## 6. 질문 (답을 주시면 판단이 바뀌는 것)

1. 가짜 스크로블의 원인이 **iOS Last.fm 앱의 "Scan & submit"뿐**이라고 봐도 되나요? 그렇다면 로그 규칙은 "이 기능을 쓰는 사용자"에게만 켜는 설정이 맞습니다.
2. 배포 대상을 **macOS 전용**으로 못 박을 건가요? 그러면 Windows 항목은 README 명시로 충분하고, `USERNAME` 수정만 하면 됩니다.
3. "Apple 로그의 과거 구간 가짜 반복"은 어떤 모양이었나요(어느 기간, 어떤 이벤트 종류, 간격)? Apple 단독 규칙 5번의 보류 지문을 정하는 데 필요합니다.
4. `config/*.txt`의 개인 규칙(아티스트 병합·연도·사진 이름)을 공개 저장소에 둬도 괜찮은가요? 개인정보 측면에서도 분리를 권합니다.
5. Apple-only에서 **`Play History Daily Tracks.csv`만 있는 입력**도 지원하나요? 지원하면 "시각 정보 없음" 모드(시간대 화면 숨김)가 추가로 필요합니다.
6. 업데이트 방식을 `git pull`로 유지하나요, 아니면 ZIP 사용자를 위한 릴리스 기반 안내로 바꾸나요?
7. UI 영어화 계획이 있나요? 있다면 문구를 지금 한 곳(`messages.ko.ts`)으로 모아 두는 게 나중 비용을 크게 줄입니다.

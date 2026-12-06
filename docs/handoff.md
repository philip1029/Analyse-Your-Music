# 인수인계 — 남은 작업과 작업별 프롬프트 (2026-12-03)

다른 AI(또는 다른 세션)가 이어서 작업할 수 있게 지금까지 한 일, 남은 일, 작업마다 그대로 붙여 넣을 프롬프트를 모았다.
작업 규칙(데이터 안전, 테스트, 비밀 정보)은 저장소 루트의 `CLAUDE.md` 에 있다. **먼저 그 파일을 읽는다.**

## 1. 지금까지 끝난 일

| 커밋 / 영역 | 내용 |
|---|---|
| `103ba31` | 스크로블 받는 곳을 ListenBrainz 로 바꿈(`scripts/fetch_listenbrainz.py`, source=`B`). 업로드용 ZIP 만들기(`export_listenbrainz.py`). Last.fm 내보내기 JSON 으로 빈 구간 채우기(`import_lastfm_export.py`). A·L 이중 기록 정리(`dedupe_al_doubles.py`, 새로고침 파이프라인에 포함). 리뷰의 보안·무결성 항목(CORS·CSRF·Host 검사, 공용 데이터 파일 해석기, 공용 잠금, `LASTFM_USERNAME`, preprocess 상태 자동 생성) |
| 이번 커밋 | Last.fm 없이 곡 길이·장르 태그·앨범 커버 채우기: MusicBrainz / Cover Art Archive 대체 경로(`backend/app/musicbrainz.py`), ListenBrainz 매핑 경로(`backend/app/listenbrainz_meta.py`, `scripts/fill_from_listenbrainz.py`). 새로고침 뒤 부가 정보 묶음의 첫 단계로 돈다. 일본어 이름 아티스트의 태그 캐시가 한 파일을 같이 쓰던 버그 수정 |

데이터 상태: 스크로블 CSV 약 4.37만 행, ListenBrainz 에 같은 기록이 올라가 있다 (사용자가 개수 일치를 확인함).

## 2. 남은 작업 (권장 순서)

각 작업은 따로 커밋한다. 끝나면 `docs/project-review-2026-12-02.md` 0절 표와 이 문서를 갱신한다.
(작업 1은 끝났다. 테스트는 `httpx` 가 없어 `TestClient` 를 쓸 수 없으므로, 엔드포인트는 `main.config_set(...)` 처럼 함수를 직접 불러 테스트한다 — `tests/test_env_config.py` 참고.)

### 작업 1. 설정 화면에 ListenBrainz 칸 — ✅ 끝남 (2026-12-03, 커밋 전 사용자 확인 대기)
- 설정 화면(데이터 구역 → ⚙️ 설정)에 ListenBrainz 토큰·유저네임 칸, "토큰 확인", "저장된 토큰 지우기" 를 넣었다.
- 규칙: 토큰·유저네임 모두 `None` = 변경 없음, `""` = 지움 (Last.fm 키처럼 비워 두면 유지). 토큰은 저장 뒤 응답에 다시 나오지 않는다(`has_listenbrainz_token` 만). `.env` 한 줄을 깨뜨리는 글자(줄바꿈·제어문자, 토큰은 띄어쓰기도)는 거부하고 아무것도 저장하지 않는다. 오류 메시지에 입력값을 넣지 않는다.
- 저장하면 `.env` 와 `os.environ` 을 같이 바꾼다 (서버 시작 때 올라온 옛 값이 남지 않게, 지울 때도 `os.environ` 에서 뺀다). `main._use_listenbrainz()` 는 `env_config.listenbrainz_configured()` 를 부른다 (`.env` 읽는 곳이 한 곳).
- `POST /api/listenbrainz/validate` (본문 `{token}`, 비우면 저장된 토큰): `scripts/fetch_listenbrainz.request_json` 을 재사용(User-Agent·속도 제한). 응답은 `{valid, user_name}` 또는 `{valid:false, error}`.
- 안 한 것: 유저네임만 넣은 경우 그 유저가 있는지 확인하는 버튼은 없다 (토큰만 확인). 화면을 브라우저로 눈으로 확인하지는 않았다 (타입 검사 통과, 엔드포인트는 함수 단위 테스트).

### 작업 2. 사용자 기능이 아닌 엔드포인트 정리 — ✅ 끝남 (2026-12-03)
- 제거: `/api/install-deps`(+ `backend/app/deps_install.py`, 설정 화면의 "📦 의존 모듈 설치" 버튼), `/api/debug/empty-album` (프런트·테스트에서 부르는 곳 없었음).
- `/api/cache/invalidate-aliases` 는 엔드포인트와 데이터 구역 버튼("🔄 매핑된 아티스트 캐시 초기화")을 없애고 `scripts/invalidate_alias_cache.py` 로 옮겼다. `config/artist_aliases.txt` 를 고친 뒤 옛 이름의 태그 캐시가 남아 있을 때 쓴다. 기본은 dry-run(지울 파일 목록만), `--apply` 로 지움, `--json` 은 마지막 줄에 결과 JSON. 지우는 것은 `backend/cache/artists/` 의 태그 캐시뿐이고 다음 새로고침 때 다시 채워진다. (`client.aliased_cache_files()` 를 새로 둬서 dry-run 이 지우지 않고 목록을 얻는다.)
- `/api/update-apply`: 화면의 업데이트 버튼이 쓰므로 유지. POST 전용이고 다른 사이트·낯선 Host 요청은 핸들러 전에 막힌다는 것을 `tests/test_endpoint_protection.py` 로 고정했다. (참고: 이 엔드포인트는 `git pull origin main` 을 실행한다. 지금처럼 다른 브랜치에서 작업 중이어도 main 을 합치려 한다.)

### 작업 3. 시간대 설정 — ✅ 끝남 (2026-12-03, 커밋 전 사용자 확인 대기)
- `.env` `TIMEZONE`(IANA 이름, 비우면 이 컴퓨터의 시간대: `TZ` 환경 변수 → `/etc/localtime`)로 통일. 변환은 `backend/app/timeutil.py` 한 곳 (`tz_name()`, `to_local()`, `today()`, `day_of()`, `day_start_uts()`/`day_end_uts()`, 문구용 `plain()`/`describe()`/`short()`). 서버는 시작할 때 이름을 확인해 잘못되면 이유를 알리고 멈춘다. 읽은 값은 프로세스 안에서 기억하므로 바꾸면 서버를 다시 켠다. `tzdata` 를 `requirements.txt` 에 넣었다.
- 교체: 분석 모듈 18개 + `main.py`, 스크립트 7개(`detect_fake_scrobbles`, `import_lastfm_export`, `dedupe_al_doubles`, `export_listenbrainz`, `fill_apple_gaps`, `fill_local_plays`, `dedupe_apple_twins`). 처음 조사에서 놓친 `fill_local_plays --since` 의 `- 9 * 3600` 도 찾아 고쳤다. 하루 길이가 다른 날(서머타임)도 달력 기준으로 맞게 계산한다 (`day_end_uts`).
- 프런트: `/api/config` 가 `timezone` 을 준다. `frontend/src/tz.ts`(`todayStr`, `monthKey`, `currentYear`, `useTimeZone`)와 순수 함수 `dateInZone.ts`. `format.ts` 의 "N일 전"(+9시간 고정), `PeriodBar` 최근 N일, `Milestones`, `ReplayStory`(올해), `Favorites`(추가 날짜)가 이것을 쓴다. 이전의 UTC 월 키(`thisMonthKey`) 버그(한국 시간 1일 0~9시에 지난달로 보임)와 히트맵의 브라우저 시간대·서머타임 의존도 같이 고쳤다.
- **안전망**: `tests/tz_harness.py` 가 합성 기록(KST 자정·월·연·주 경계 포함)으로 API·분석 함수 115개를 불러 결과 해시를 모은다. `tests/golden/tz_seoul.json` 은 **변경 전 코드**에서 뽑은 서울 기준 값이고 `tests/test_timezone_golden.py` 가 같은지 확인한다. UTC·America/New_York 에서는 89·94개가 달라지고 시간대와 무관한 합계류는 그대로임을 대조 테스트로 확인한다. 서울 기대값을 쓰던 기존 테스트 13개 파일은 이 컴퓨터가 서울이라 우연히 통과하던 것이어서 `tests/seoul_tz.py` 로 고정했다 (UTC·뉴욕·오클랜드 시스템 시간대에서도 전체 통과).
- 일부러 그대로 둔 것: 로그·CSV 열 이름(`kst_time`, `by_day_kst`, `apple_log_end_kst`, `start_kst` 등)과 내부 열 `datetime_kst` (옛 기록과 형식 호환; 값은 설정한 시간대를 따른다). 변경 기록의 "적용 시각"(`datetime.now()` 로 찍는 `checked_at`, `removed_at` 등)은 서버 컴퓨터의 시각 그대로. `album_years` 의 연도 범위 검사(`date.today().year`).
- 알아 둘 것: `main.ai_prompt`, 주간 기간 프롬프트(`ai_prompt_period("week")`), 동적 태그 변화(`taste_evolution(mode="dynamic")`)는 **동점 순서가 파이썬 해시 시드에 따라 달라진다** (기존 문제, 이번 변경과 무관). 안전망은 `PYTHONHASHSEED=0` 하위 프로세스로 돌려 피한다. 고치려면 정렬에 이름 같은 2차 키를 더한다.
- 안 한 것: 설정 화면에 시간대 칸(`.env` 로만 바꾼다), 브라우저에서 화면을 직접 눈으로 확인. 프런트는 타입 검사 + `dateInZone.ts` 를 Node 로 직접 검증했다 (프런트에는 테스트 도구가 없다).

### 작업 4. Apple 파일 일반화 — ✅ 끝남 (2026-12-03)
- **보관함 XML 이름** (`backend/app/apple_inputs.py` `find_library_xml`): `전체.xml` 로 못 박혀 있던 6곳(설정 상태, 체크리스트, `preprocess.load_log`, `fill_local_plays`(기본 경로가 `data/apple/전체.xml` 이었다), `fill_apple_gaps`, 안내 문구)을 한 탐색 함수로 바꿨다. ① 알려진 이름(`전체.xml`, `Library.xml`, `ライブラリ.xml`, `iTunes Music Library.xml` 등 13개, 대소문자 무시) → ② 없으면 폴더 안 `.xml` 중 plist 에 `Tracks` 키가 든 파일(앞 256KB 만 훑어 큰 파일을 통째로 읽지 않는다). 여럿이면 가장 큰 파일 (플레이리스트 내보내기도 `Tracks` 가 있지만 보관함 전체가 더 크다 — 결정적). 플레이리스트 XML 이름도 넓혔다 (`find_playlist_xml`).
- **재생 로그 필수 열**: `Apple Music Play Activity.csv` 에 필수 열(`Event Type`, `Event Start Timestamp`, `Song Name`, `Play Duration Milliseconds`, `Media Duration In Milliseconds`)이 없으면 `row.get()` 이 None 이라 조용히 0건이 되던 것을, **어떤 열이 없는지 알려 주고 멈추도록** 했다 (`require_columns`: `detect_fake_scrobbles.load_apple_activity` 가 부르므로 전처리·이중 기록 정리 모두 적용). 세션을 다시 만드는 `build_apple_sessions` 는 열이 더 필요해서(`SESSION_REQUIRED`) `KeyError` 대신 열 이름을 알려 준다. 머리글의 BOM 도 처리한다.
- **화면**: 데이터 구역 Apple 파일 체크리스트가 `problem` 을 보여 준다 — XML 을 못 찾으면 이유와 받는 법(이름은 달라도 된다), 재생 로그에 열이 없으면 ⚠️ 와 없는 열 이름. `fill_local_plays` 에 `--apple-dir` 를 추가했다 (기본: `--xml` 없으면 `.env` 의 `APPLE_ACTIVITY_DIR`, 없으면 `<data-dir>/apple`).
- 테스트(`tests/test_apple_inputs.py`, 합성 XML·CSV만): 이름별 탐색, 이름이 달라도 Tracks 로 찾기, 플레이리스트보다 보관함 우선, 못 찾음 설명, 체크리스트·설정 상태가 같은 탐색 사용, 필수 열 누락 이름 알림, `fill_local_plays` 가 `Library.xml` 로 동작. 이 변경으로 작업 7 의 합성 재생 로그에 `Play Duration Milliseconds` 열이 없던 것이 드러나 테스트 데이터를 고쳤다 (실제 Apple 파일에는 있는 열).
- **알아 둘 것**: 실제 Apple 내보내기의 열 이름이 바뀐 새 형식이면 이제 조용히 0건이 아니라 멈춘다 (그게 의도). 새 열 이름은 `apple_inputs.PLAY_ACTIVITY_REQUIRED` 에서 고친다. 골든 테스트의 "개인 data 불변" 검사는 앱 서버가 켜져 있을 때 서버가 쓴 파일에 흔들려서, 스크립트가 만드는 파일(잠금·규칙·정리 로그·상태)만 보도록 좁혔다.

### 작업 5. 개인 규칙과 기본값 분리 — ✅ 끝남 (2026-12-03, 사용자 결정: 개인 규칙은 저장소에서 뺀다)
- 사용자 규칙은 `data/rules/<이름>.txt`(gitignore)로 옮겼고, 앱이 직접 쓰는 병합 화면·연도 편집도 여기에 쓴다. 경로는 `backend/app/rules.py` 의 `rules.path()` 하나로만 구한다 (환경 변수 `AYM_RULES_DIR` 로 폴더를 바꿀 수 있다 — 테스트·여러 프로필용). `config/defaults/` 는 git 에 올라가는 배포용으로, 개인 규칙 파일 6개는 **주석(형식 설명)뿐**이고 `fun_words.txt`·`recommend.txt` 는 코드 내장 기본값과 같은 범용 기본값이다.
- 규칙 파일이 아직 없으면 `rules.migrate()` 가 서버 시작(lifespan)과 `normalize_artists.py`·`normalize_titles.py` 시작 때 한 번 만든다: 옛 위치 `config/<이름>.txt` 가 있으면 그 내용을 옮기고(예전 버전에서 업데이트한 사용자), 없으면 `config/defaults` 를 복사한다. 이미 있는 파일은 절대 덮어쓰지 않는다. `path()` 와 모듈 가져오기는 디스크를 건드리지 않는다.
- 생성물 `artist_canonical.txt`(`normalize_artists.py` 가 만든다)는 `data/artist_canonical.txt` 로 옮겼다 (기본 `<data-dir>/artist_canonical.txt`).
- 옮긴 결과 검증: 규칙 파일 8개 + canonical 을 원본과 **바이트 단위로 비교**했고, 새 위치에서 읽은 규칙 개수가 옛 파일(HEAD)과 같다 (아티스트 병합 11, 제목 병합 70, 별칭 4, 앨범 연도 11). 옛 `config/*.txt` 는 작업 트리에서 지웠고 git 기록에는 남아 있다.
- **주의(남은 결정)**: 이미 올라간 옛 커밋에는 개인 규칙이 남아 있다. 지금부터 추적에서 빠질 뿐이다. 공개 저장소로 올리기 전에 기록에서도 지우려면 git 기록을 다시 써야 하고(`git filter-repo` 등), 그건 되돌릴 수 없는 일이라 사용자가 정한다.
- 테스트: `tests/test_rules.py` (위치·옮기기·덮어쓰지 않음·기본값에 개인 규칙 없음), 파이프라인 하니스와 `test_normalize_artists` 는 규칙 폴더를 임시 폴더로 지정.

### 작업 6. 파이프라인 기준값을 설정 파일로 — ✅ 끝남 (2026-12-03)
- 코드에 박혀 있던 기준값 13개를 `backend/app/pipeline_settings.py` 의 `SPEC`(기본값·허용 범위)으로 모았고, 바꾸려면 `data/rules/pipeline.txt` 에 `키 = 값` 을 적는다 (작업 5 의 규칙 폴더. 서버가 켜질 때 `config/defaults/pipeline.txt` 의 설명 파일이 복사돼 있다). **기본값은 지금까지 코드에 있던 값 그대로**라 결과가 바뀌지 않는다 (`tests/test_pipeline_settings.py` 가 옛 값과 같은지 고정, 파이프라인 골든도 그대로 통과).
- 키: `context_seconds`, `clash_tolerance`, `log_rules`(1=Apple 재생 로그로 가짜 판정, 0=끔: 완전 중복·충돌 규칙만) — 전처리 / `max_loop_gap_seconds`, `duration_tolerance_seconds` — 가짜 스크로블 판정 / `al_hold_window`, `al_edge`, `al_claim` — A/L 이중 기록 정리 / `apple_session_pos_tol_ms`, `apple_session_time_gap_sec` — Apple 세션(`fill_apple_gaps` 도 사용) / `local_play_gap_s`, `local_play_default_duration_s` — 로컬 재생 추정 / `apple_twins_max_gap` — Apple 쌍둥이 정리(`--max-gap` 으로도 줄 수 있다). 백업 보관(`BACKUP_KEEP`, `BACKUP_KEEP_DAYS`)은 환경 변수로 이미 있어 그대로 뒀다.
- 모르는 키·숫자가 아닌 값·범위 밖의 값은 무시하고 기본값을 쓰며 stderr 에 이유를 남긴다. 값은 프로세스가 시작할 때 한 번 읽는다 (바꾸면 서버를 다시 켠다). 스크립트의 상수 이름(`CLASH_TOLERANCE` 등)은 그대로라 기존 테스트·코드가 쓰는 이름은 바뀌지 않았다.
- 안 한 것: `PREPROCESS_UNKNOWN_TRACKS`(`.env`)는 이미 있어서 옮기지 않았다. 설정 화면에서 이 값들을 편집하는 UI 는 없다 (파일로만).

### 작업 7. 작은 무결성 수정 묶음 — ✅ 끝남 (2026-12-03)
- **통일 후 키 겹침** (`normalize_artists.py`·`normalize_titles.py`): 이름을 바꾸면 이미 있는 행과 키(uts+artist+track)가 같아지는 행 하나 때문에 `SystemExit` 로 전체가 멈추던 것을, **그 행만 그대로 두고** 나머지는 바꾸도록 했다. 겹치는 행은 `data/artist_normalize_pending.csv` / `data/title_normalize_pending.csv` 에 남고(매 실행마다 지금 상태로 다시 쓴다), 요약 JSON 에 `pending` 개수가 들어간다. "바뀌지 않는 행이 항상 이긴다"는 결정적 규칙이고, 바꾼 행만 변경 기록에 들어간다. 전부 건너뛰면 백업·쓰기도 하지 않는다.
- **백업 보관** (`csv_backup.py`): 같은 초에 만든 백업이 서로 덮어쓰던 것을 `_2`, `_3` 일련번호로 막았다 (이름 순서도 맞게 정렬). 정리 기준은 개수 **그리고** 기간: 최근 `BACKUP_KEEP`(기본 5)개는 항상 남기고, 그보다 오래된 것도 `BACKUP_KEEP_DAYS`(기본 30)일 안이면 남긴다. 둘 다 넘은 것만 지운다 (`BACKUP_KEEP_DAYS=0` 이면 예전처럼 개수만). 하루에 여러 번 새로고침해도 한 달 전 백업까지 밀려 지워지지 않는다.
- **Apple 재생 수 집계** (`detect_fake_scrobbles.py`): 곡명만으로 세던 것을, 카탈로그(Apple 라이브러리 JSON)가 **확실히 다른 아티스트의 곡**이라고 아는 (곡명, 앨범) 재생은 빼도록 했다 (예: 여러 아티스트의 "Intro"). Apple 로그에는 아티스트 열이 없어서 카탈로그의 (곡명, 앨범) → 아티스트 대응을 쓴다. **모르면 빼지 않는다**: 카탈로그가 없거나, 이 아티스트의 곡으로 라이브러리에 없거나(표기가 달라서일 수 있다), 앨범을 몰라 가를 수 없으면 예전처럼 곡명 기준이다 — 진짜 기록을 지우는 쪽으로는 틀리지 않게. 같은 곡명을 가진 아티스트가 하나뿐이면 앨범 없이도 그 아티스트로 본다.
- 테스트: `tests/test_normalize_artists.py`·`test_normalize_titles.py`(키 겹침), `tests/test_csv_backup.py`(일련번호·기간), `tests/test_apple_attribution.py`(아티스트별 집계). 파이프라인 골든은 **최종 CSV·변경 기록은 그대로**, 요약 JSON 에 `pending` 키가 생겨 해시 2개만 갱신했다.

### 작업 8. 회귀 안전망 — ✅ 끝남 (2026-12-03)
- **엔드포인트 스모크** (`tests/test_endpoint_smoke.py`): 모든 GET 엔드포인트(55개)를 데이터 없음 · 헤더만 있는 빈 CSV · 700행 · Apple(A)만 있는 데이터로 부른다. `httpx` 가 없어 `TestClient` 대신 ASGI 앱을 직접 불러서 실제 라우팅과 보안 미들웨어를 거친다. 네트워크는 막고, 개인 `data/`·`backend/cache/` 가 바뀌지 않았는지도 확인한다. 네트워크가 필요하거나 캐시를 쓰는 7개는 이유와 함께 `SKIP` 에 적혀 있다. 새 GET 엔드포인트가 필수 쿼리 매개변수를 늘리면 `REQUIRED` 에 값을 추가하라고 테스트가 알려 준다. **이 테스트가 찾은 실제 버그 2개를 고쳤다**: 기록이 0행인 기간에서 `/api/ai-prompt`, `/api/ai-prompt/periods` 가 서버 오류(500)를 냈다 (이제 안내 문구와 빈 목록).
- **파이프라인 골든** (`tests/pipeline_harness.py`, `tests/test_pipeline_golden.py`, 고정값 `tests/golden/pipeline.json`): 합성 L+B+A+M 기록과 합성 Apple 로그(재생 로그 CSV + 카탈로그 zip)로 앱의 새로고침 순서(전처리 → 아티스트 통일 → 제목 통일 → A/L 이중 기록 정리)를 임시 폴더에서 돌리고 요약 JSON·최종 CSV·변경 기록의 해시를 고정한다. 시나리오: 정상 재생, A+L 이중 기록, 같은 곡 6번 반복 스캔, L 에만 있는 곡, 대소문자 표기 차이, M·B 행. "기록 단계(Apple 로그 없음) → 새 기록 + 새 Apple 내보내기" 순서로 돌려 실제 흐름을 따른다. 규칙을 일부러 바꾸면 `python3 tests/pipeline_harness.py > tests/golden/pipeline.json` 으로 다시 뽑고 이유를 커밋 메시지에 적는다. 이중 기록 정리는 Apple 로그의 **마지막 날**은 판정하지 않으므로 시나리오의 로그가 며칠 더 이어지게 했다.
- **고친 것(부수)**: 정리 스크립트 12개가 `--data-dir` 을 임시 폴더로 줘도 진짜 `data/scrobbles.lock` 을 잡았다 (인자를 해석하기 전에 잠금을 잡기 때문). `csv_backup.argv_data_dir()` 로 `--data-dir` 을 미리 읽어 처리하는 폴더 옆에 잠금을 둔다. 기본(`data/`)은 그대로다.

### 작업 9. 첫 실행 마법사 (큼, UI)
- 데이터가 없으면 마법사만 보여 준다: 받을 곳 선택(ListenBrainz / Last.fm / Apple) → 키·토큰 → 첫 수집 → 첫 정리 **미리보기 → 적용**. 리뷰 3-2절 "첫 사용자가 길을 잃는 곳" 참고.

### 작업 10. 기능 통합 (중점 A, 큼, 결정 필요) — 🚧 진행 중 (2026-12-05: 결정 확정, S1·S2·S3 끝남)
- **세션 계획·사용자 결정(D1~D6)·세션별 프롬프트는 `docs/layout-restructure-plan.md`.** 진행: S1 상세 서랍(커밋 `fa2c2ef`) ✅, S2 눌러지지 않던 곳 연결 ✅, S3 상세 정보 추가·MusicBrainz 링크(`mbLink`) ✅ (커밋 `82e303d`). S4 기록 정리 통합 ✅, S5 내보내기 통합(`ExportPanel.tsx`, 커밋 `a6219ea`) ✅, S6 요약 구역 정리(이정표 한 줄 흡수 · Top 10 제거 · 추천 카드에 다시 들을 만한 것 합침) ✅. 레이아웃 정리 세션 S1~S6 모두 끝남.
- 아래는 처음 적은 요구 (참고).
- 리뷰 3-2절 기능 정리표대로 내보내기(범위 × 형식) 하나, 공유 하나, 기록 정리 한 화면, 추천과 다시 듣기 합치기.
- 디자인 시안이 `docs/design-proposal*.html`(커밋 안 됨, 로컬에만 있음)에 있다. **어느 시안으로 갈지 사용자에게 먼저 묻는다.**

### 작업 11. Apple 기록만으로 시작하기 (중점 C, 큼)
- 리뷰 3-4절의 단계 1~8 을 그대로 따른다 (`PRIMARY_SOURCE=lastfm|apple`, `scripts/import_apple.py`, 증분 가져오기 원장, 파이프라인 분기, 나중에 Last.fm/ListenBrainz 연결).
- 작업 4(필수 열 검사)와 작업 8(골든 테스트)이 먼저 있어야 안전하다.
- **사용자 결정 (2026-12-03, 기록만 — 구현은 나중에)**:
  - `Apple Music - Play History Daily Tracks.csv` 만 있는 입력도 **지원한다**. 이 입력은 재생 시각이 없으므로 "시각 정보 없음" 모드에서 **시각이 필요한 화면은 숨긴다**
    (시간대별 차트·청취 시계·하루 상세·일 단위 이하 레이스·시각을 쓰는 Did you know). 날짜만 있어도 되는 일별 히트맵·월별/연별 추이·순위는 그대로 보여 준다 (리뷰 3-4절 "Apple 로그만으로는 알 수 없는 것" 참고).
  - Apple 단독 판정에서는 **재생 간격이 곡 길이와 같아도 지우지 않는다** (아래 3번 답변: 가짜 반복은 Last.fm 앱이 만든 것이라 Last.fm 이 없는 사용자에게는 같은 지문이 생기지 않는다). Apple 로그 자체에 가짜 반복이 있는지는 확인된 바 없어 그 규칙은 보류한다.

### 작업 12. 통계 기준 정리 (2026-12-03 검토 결과, 하위 작업별로 따로 커밋)
통계의 뼈대는 유지하고, "무엇을 셀지(횟수/시간)"와 "무엇과 비교할지"를 통일한다. 새 통계를 늘리지 않는다.
모든 변경은 규칙 기반이고, 기준값은 상수나 설정으로 드러낸다. 바꾸기 전후 결과를 합성 데이터 테스트로 비교한다.

- **12-1. 횟수/시간 기준 통일 (사용자 결정 2026-12-03: 재생 횟수가 기본, 시간은 보조 → 우선순위 맨 뒤로)**
  - 기본값은 지금처럼 **재생 횟수**로 두고, 시간은 "보조 보기"로 얹는다 (시간 기준으로 갈아타지 않는다). 순위·분포마다 보조로 시간을 볼 수 있게 토글 하나로 통일하는 정도면 된다
    (`analysis/monthly_leaders.py` 의 `metric="time"` 이 이미 있는 예). 짧은 곡 유리 문제는 시간 보기에서 확인하는 것으로 충분하다.
  - 시간은 지금 `analysis/listening_time.py` 가 "횟수 × 곡 길이"(상한 추정)로 계산한다. **Apple(A) 행은 Play Activity 의 실제 재생 시간**
    (`Play Duration Milliseconds`, 세션 합산값)을 쓰도록 바꾼다. A 행에 그 값을 어디에 남길지(CSV 새 열 vs 별도 캐시)부터 정하고 사용자에게 확인한다.
  - 곡 길이를 아는 비율(coverage)을 시간 기준 화면에 늘 함께 보여 준다.
- **12-2. 지역권 트렌드를 아티스트 국가 기준으로**
  - `analysis/trends.py` `classify_region` 이 이름의 글자(한글·가나·라틴)로 권역을 나눠서, 영어 이름 일본 아티스트(예: Fishmans)가 서양으로 잡힌다.
  - ListenBrainz `GET /1/metadata/artist/?artist_mbids=...` 응답의 `area`(예: "Japan")를 `backend/app/listenbrainz_meta.py` 의 `fill_tags` 단계에서 함께 저장하고
    (새 캐시, 예: `backend/cache/artist_area.json`), 국가 → 권역 표로 판단한다. 국가를 모르면 지금 규칙(글자·태그)으로 대신한다. 국가로 판단한 비율을 화면에 보여 준다.
- **12-3. 다양성 지표 교체**
  - `analysis/diversity.py` 의 정규화 엔트로피는 기간이 달라도 0.73~0.81 로 거의 안 움직이고, "상위 10% 항목 비중"은 라이브러리 크기에 따라 기준이 변한다.
  - "유효 아티스트 수"(= 2^엔트로피, "사실상 N명을 듣는 셈")와 "상위 10명 비중"(고정 10명)으로 바꾼다. 기간끼리 비교할 수 있게 같은 기간 길이로 계산한다.
- **12-4. 꾸준함 표시를 읽히는 숫자로**
  - `analysis/consistency.py` 의 구간 기준(처음 들은 달 ~ 마지막 달)은 맞다. 화면의 "고름 0.62" 대신 "들은 달 비율(18/24개월)"과 "가장 많이 들은 달의 비중"을 보여 준다.
    정렬 기준은 그대로 둬도 된다.
- **12-5. 급상승·급하락을 비중 변화로**
  - `trends.compute_artist_delta_ranking` 은 최근 N주 vs 이전 N주 재생 수 차이라 원래 많이 듣던 아티스트가 늘 위에 온다. 전체 대비 비중의 변화로 보고, 최소 재생 수 기준을 둔다.
- **12-6. 장르를 MusicBrainz 장르 목록 기준으로**
  - 태그 캐시에 Last.fm 태그(사용자 태그, "seen live" 같은 잡음)와 MusicBrainz 장르가 섞여 척도가 다르다. 분포·변화·레이스에서 MusicBrainz 장르 목록에 있는 이름만 쓰고
    아티스트당 상위 3개만 반영한다. 장르 목록은 ListenBrainz 응답의 `genre_mbid` 가 있는 태그로 모으거나 MusicBrainz 장르 목록을 파일로 둔다. 반영 비율을 함께 보여 준다.
- **12-7. 처음 들은 곡(발견)의 기록 시작 직후 부풀림 — 보류 (사용자 결정 2026-12-03: 처음 들은 곡은 지금 그대로 둔다)**
  - `analysis/discovery.py` 는 데이터에서 처음 나온 시점을 "발견"으로 본다. 기록 시작 후 몇 달은 예전부터 듣던 것도 새로 발견으로 잡힌다.
    처음 N개월(설정값, 기본 3)은 "기록 시작 전부터 들었을 수 있음"으로 표시하거나 월별 발견 수에서 뺀다.
- **12-8. 추정 기록(M) 분리**
  - 로컬 재생 추정(M) 행은 재생 시각이 추정이라 시간대·요일·히트맵·하루 상세 같은 시각 기반 통계에서 뺀다 (합계·순위에는 남긴다).
- **12-9. 정리·통합 (작업 10 과 같이)**
  - Did you know?(`analysis/fun_facts.py`) — **사용자 결정 2026-12-03: 줄이지 않고 더 다양하게 한다.** 특정 단어 이야기(`_title_words`, `_top_title_word`)는 재밌으니 **남긴다**
    (이 항목의 옛 안 "제목 글자 계열을 뺀다"는 폐기). 다만 "확실히 노잼"인 후보가 있으니 **사용자에게 어느 것인지 먼저 받아서** 그것만 뺀다 (24종 목록과 예시 문장을 보여 주고 고르게 한다).
    **제거 완료(2026-12-03, 사용자 결정)**: 리마스터·에디션 앨범 수(`_reissues`), 가장 많이 듣는 요일·시간(`_favorite_slot`), 가장 많이 들은 날(`_biggest_day`). 뒤의 둘은 요약의 "하루 중 N시에 가장 많이 듣고 요일로는 X요일"·"가장 바쁜 요일"과 카드의 "가장 많이 들은 날"(`OverviewCards.tsx`)이 이미 보여 줘서 뺐다. N년 전 오늘(`_on_this_day`)은 사용자가 특히 좋다고 했으니 그대로. 그 밖에 화면에 같은 정보가 부분적으로 있는 후보(새벽 청취, 이번 달 새 아티스트, 주말 비교, 자정 넘김)는 아직 남겨 뒀다 — 사용자 판단 대기.
    (2026-12-05) 후보에 선택 필드 `refs`(문장 속 눌러 열 수 있는 아티스트·앨범·곡 이름과 정확한 대상)를 추가해 카드의 이름이 상세 서랍을 연다. 새 후보를 만들 때 대상이 하나로 정해지면 `_ref`/`_row_refs` 로 같이 담는다.
    다양화 아이디어(모두 규칙 기반): 색 단어 묶음, 계절 단어를 실제로 그 계절에 들었는지, 숫자가 든 제목, 아티스트·앨범 이름의 단어. 고정 임계값(`MIN_*`)은 데이터 크기에 비례하게 바꾼다.
  - 상위 10위 목록이 리포트 카드(`report_card.py`), 리플레이 스토리, 음악 순위에 따로 있다 → 기간 리포트 계산 하나로 합치고 화면은 보여 주는 방식만 다르게.
  - 추천 앨범(`recommend.py`)과 "다시 들을 만한 것"을 하나로 (추천 규칙은 유지).
- **방향**: 숫자에는 비교 기준(평소·작년 이맘때·내 평균)을 붙이고, 아는 비율이 낮은 값(시간·장르·연대·국가)은 같은 규칙으로 흐리게 또는 "추정" 표시를 한다
  (`analysis/decades.py` 의 `RELIABLE_COVERAGE = 0.7` 을 공용 기준으로).
- **권장 순서**: 12-2 → 12-3·12-4 → 12-6 → 12-5·12-8 → 12-9 → 12-1(후순위). 12-7 은 보류. 작업 8(골든 테스트)이 있으면 더 안전하다.

> 프롬프트: "CLAUDE.md 와 docs/handoff.md 작업 12 를 읽고, 12-N 하나만 진행해 줘. 바꾸기 전에 지금 계산 방식과 바꿀 방식을 실제 함수 이름과 함께 보여 주고, 화면에서 무엇이 달라지는지 예시 숫자로 설명해 줘. 내가 확인한 다음에 고쳐."

### 작업 13. UI 문구를 한 곳으로 모으기 (영어화 준비) — 구현 보류 (사용자 결정 2026-12-03: 영어화는 하고 싶다)
- 화면 문구가 `frontend/src/*.tsx` 곳곳에 한국어로 박혀 있다. 영어화는 나중에 하더라도 **지금 문구를 한 곳(예: `frontend/src/messages.ko.ts`)으로 모아 두면** 비용이 크게 준다. 백엔드가 내려주는 안내·오류 문구(`{"error": "..."}`)도 같은 방식으로 모을지 정한다.
- 새로 만드는 화면(작업 9 첫 실행 마법사 등)부터 이 방식으로 쓰면 이미 쌓인 문구를 나중에 옮기는 양이 늘지 않는다.

### 작업 15. 앨범 이름 맞추기 (MusicBrainz 등록 이름) — ✅ 끝남 (2026-12-03, 사용자 요청: 커밋 전 확인 대기)
- 요청: 앨범 이름이 MusicBrainz 와 달라 메타데이터를 못 찾는 것(예: ‘To Heart’ → ‘To Heart Original Sound Track’)을 모아서 고치는 칸. Library 도구 메뉴의 "앨범 이름 맞추기".
- 동작: `backend/app/album_registry.py` 가 재생 많은 순으로 앨범을 MusicBrainz 에서 확인한다 (같은 아티스트의 release-group 중 제목이 정규화해서 같으면 등록됨).
  아니면 제목이 서로 포함되는 같은 아티스트의 것을 후보로, 없으면 아티스트를 빼고 제목만으로 찾은 것을 "아티스트가 달라요" 후보로 보여 준다. **후보는 보여 줄 뿐 자동 적용하지 않는다** (추측 금지).
  결과는 `data/album_registry.json` 캐시 (네트워크 오류는 캐시하지 않음, '그대로 두기' 표시 포함).
- 이름 바꾸기는 새 기능이 아니라 기존 앨범 제목 병합 규칙(`data/rules/title_merge.txt`, `normalize_titles.py --apply`: 백업·변경 기록·되돌리기)을 쓴다. 통일 이름이 내 기록에 없어도 되도록 `title_merge.preview(..., allow_new=True)`, `POST /api/title-merge` 에 `allow_new` 를 더했다 (아티스트 병합의 `rename` 과 같은 방식).
- 자동화: `scripts/check_album_registry.py` (전부·이어서·`--limit`·`--list`·`--dry-run`), 화면의 "전부 확인하기"는 같은 스크립트를 백그라운드로 돌리고, 스크롭 불러오기(`_fill_metadata`)가 연도 조회 뒤에 새 앨범을 자동 확인한다 (MusicBrainz 호출이 겹치지 않게 순서대로). 잠금 `data/album_registry.lock`.
- 아티스트 표기가 MusicBrainz 와 다른 경우(빈지노 / Beenzino): `artist_aliases.txt` 교체 이름 → 없으면 MusicBrainz 아티스트 검색(이름·별칭이 딱 하나로 맞을 때)으로 대표 이름을 찾아 다시 조회한다. 제목이 같으면 등록됨(`mb_artist` 표시). 커버·연도 조회 쪽이 같은 이유로 놓치는지는 확인하지 않았다.
- "바꿨는데도 못 찾음" 탭: 이 화면에서 바꾼 이름(앨범 제목 병합 규칙의 통일 이름)이 MusicBrainz 에서도 안 찾아지면 따로 모은다 (`state=renamed_missing`). 바꾼 직후 새 이름을 바로 다시 확인한다.
- 판정 규칙을 바꾸면 `VERSION` 을 올린다 (낮은 버전의 캐시 항목은 다시 확인).
- 엔드포인트: `GET /api/album-registry`, `POST /api/album-registry/scan`(백그라운드 시작), `POST /api/album-registry/item`. 테스트: `tests/test_album_registry.py` (가짜 MusicBrainz).
- 아직 안 한 것: 앨범이 **비어 있는** 곡(앨범 열이 빈 기록)을 MusicBrainz 의 곡→앨범으로 채우는 일, 곡 제목 쪽 맞추기, 확인 결과를 연도·커버 조회 순서에 반영하는 일.

### 작업 16. 이름 기준을 MusicBrainz 로 (사용자 결정 2026-12-04: "모두 musicbrainz 앨범 등록 기준")
- 1단계 ✅ (커밋 전 확인 대기): 앨범·아티스트 이름. "앨범 이름 맞추기" 화면의 "MusicBrainz 기준으로 한꺼번에 바꾸기" (`GET /api/album-registry/bulk-plan`, `POST /api/album-registry/bulk`).
  계산만 먼저 보여 주고 체크한 것만 적용한다. 아티스트를 먼저 바꾸고(앨범 규칙은 새 아티스트 이름으로 남김) 앨범을 바꾸며, 정리 스크립트는 각각 한 번만 돌려 백업도 한 번씩이다.
  기본 선택: 아티스트는 이름만 바뀌는 것(합쳐지는 것은 해제), 앨범은 The/EP/Single 차이뿐인 것만. 후보 하나라고 맞는 것은 아니다(Blackstar → Blackstar Radio Edits).
- 2단계 (안 함): 곡 제목과 곡별 아티스트를 MusicBrainz 앨범 곡 목록·길이로 맞추기 (Tori no Uta 의 Lia / VISUAL ARTS / Key 갈라짐은 여기서 푼다. Key 쪽은 Last.fm 이 `(off vocal version)` 으로 적은 보컬 없는 버전일 수 있어 사용자 확인 필요).
- 3단계: 정한 이름은 규칙 파일에 남아 새 기록에도 자동 적용 (1단계가 이미 이 방식).
- 병합 기록 기억 ✅ (커밋 전 확인 대기): 아티스트를 병합해도(`LIA & VISUAL ARTS / Key -> Lia`) 집계가 갈라지지 않는다. `analysis/keys.py` 의 `merge_history_parts()` 가 `artist_merge.txt` 의 "변형 -> 통일 이름"에서 변형의 크레딧 구성 요소를 통일 이름에 더해 `_cluster_artists` 에 넘긴다 (파일이 바뀌면 다시 읽음, 이어진 병합 3단계까지). Tori no Uta 가 병합 뒤 58+9 로 갈라졌다가 67 로 돌아오는 것을 실제 데이터로 확인. 테스트 `tests/test_keys.py::MergeHistoryClusterTest`.
- 한꺼번에 바꾸기 안전장치 ✅: 이미 병합 규칙(`artist_merge.txt` 양쪽 + `artist_canonical.txt` 양쪽)에 있는 이름은 `locked` 로 계획에서 빼고 `mapped` 로만 알려 준다 (기존 매핑 방향을 뒤집지 않음). 다른 표기와 크레딧 구성 요소를 공유하는 아티스트는 `linked` 표시에 기본 선택 해제.
- 이름 변경 뒤 이름 키 저장소 점검 ✅ (2026-12-04, 커밋 전 확인 대기): 병합 규칙 48개 기준으로 확인. 태그 캐시(별칭 해석)·직접 올린 커버는 문제 없음. 고친 것: ① 곡 길이 — `DurationLookup._get` 이 병합 전 이름의 길이를 이어 씀 (Tori no Uta 58행이 0분이던 문제), ② 즐겨찾기 — `library.select_rows` 가 `keys.merged_targets` 로 병합 전 이름을 찾음, ③ 앨범 커버 — `/api/album-art` 가 앨범 대표 아티스트·병합 전 이름의 캐시 커버로 대체 조회. 병합 규칙 읽기는 `keys._load_merges()` 한 곳(artist_merge.txt + 규칙 폴더 옆 artist_canonical.txt). 남은 것: 연도 8건·사진 1건은 병합 전 이름에만 있으나 새로고침 파이프라인이 MusicBrainz 로 다시 채운다.
- 알려진 한계: 앨범 규칙은 아티스트 이름 기준이라, 앨범을 바꾼 뒤 아티스트를 따로 바꾸면 옛 규칙이 안 맞는다 (한꺼번에 바꾸기는 이 순서를 지킨다). 같은 곡의 Apple/Last.fm 이중 기록이 제목 차이로 정리에서 빠질 수 있다 (Tori no uta / Tori no Uta (off vocal version)).

- 이후 고친 것 (2026-12-04, 커밋됨): MusicBrainz 검색이 릴리스 표기(`artist:`)와 대표 이름(`artistname:`) 둘 다로 찾음 (혁오↔HYUKOH), "A/B" 처럼 기호로 이어진 제목은 부분 검색 보조(`_title_parts`, 제목이 정규화해서 같을 때만 채택),
  역방향 이름 바꾸기 규칙은 `title_merge._without_inverse` 로 되돌리기, 등록된 앨범이 철자만 다르면 `mb_title` 로 "이 표기로 바꾸기" 제안 (`album_registry.VERSION=8`, 이전 등록 결과는 `TRUSTED_OLD` 로 유지 — 다시 확인해야 `mb_title` 이 채워짐),
  앨범 연도가 병합 전 이름에서 이어짐(`album_years.get` 의 `merged_sources`), 이미지 프록시 재시도(404/429/5xx, `RETRIES=2`).
- 아티스트 사진이 없을 때 그 아티스트의 가장 많이 들은 앨범 커버를 대신 쓰는 설정 (데이터 화면 체크박스, `.env ARTIST_ALBUM_COVER_FALLBACK`, 기본 켜짐; `artist_cover.top_albums`, `/api/artist-art` 가 `source: "album"` 으로 알림).

- Replay·공유 이미지 다듬기 (2026-12-04): 요약 이미지(`Share.tsx` `head`/`drawBrand`)와 레이스 영상의 로고를 Replay 머리글처럼 위 오른쪽으로 통일. Replay 의 이정표는 최종 달성 기록을 큰 숫자로(`MilestoneList`), 빈 아래쪽을 채우는 그림 추가(새로 만난 음악 월별 막대 `NewByMonth`, 가장 많이 들은 날 `CalendarArt`, 장르 8개).
- Replay 배경 음악: 슬라이드마다 Deezer 30초 미리듣기(`lastfm/track_preview.py`, `GET /api/track-preview`, 캐시 `backend/cache/track_previews/`)를 `replayMusic.ts` 가 틀고 ♪ 버튼으로 끈다(설정은 브라우저에 저장). 곡 고르기는 규칙: 1위 노래·앨범·아티스트 슬라이드는 그 항목의 곡, 나머지는 올해 많이 들은 노래를 차례로(`assignMusic`). Deezer 결과는 아티스트 이름과 제목(+버전 꼬리표)이 정규화해서 같은 것만 쓰고 Instrumental·Live·Remix 등 다른 버전은 제외 — 크레딧 이름이 다른 곡은 못 찾을 수 있다(그 슬라이드는 무음). 규칙을 바꾸면 `track_preview.VERSION` 을 올려 캐시를 버린다.

### 작업 17. 청취 스타일 (규칙 기반 취향 라벨) — ✅ 끝남 (2026-12-04)
- 사용자가 YouTube Music 연말 요약·stats.fm "Your February report" 예시에서 월간 리포트와 규칙 기반 취향 라벨을 골랐다. 처음엔 Replay 식 슬라이드 스토리로 만들었지만 "카드 말고 기존 기간 선택으로 사이트에 그대로 나오게" 라는 요청으로 **스토리는 버리고**
  개요 구역의 "청취 스타일" 섹션(`frontend/src/StyleCard.tsx`, TopCards 아래)으로 바꿨다. 위쪽에서 고른 기간(전체·연·월·직접 입력, `buildQuery`)을 그대로 따른다. 지난 기간 비교는 개요 카드(OverviewCards)가 이미 하고 있어 넣지 않았다.
- 백엔드: `analysis/period_report.py` 의 `build_range_report(df, start, end)` → `GET /api/report/style?start=&end=`. 취향 라벨(`taste_label`) + 새로 만난 음악(`discoveries`: 그 기간 전엔 한 번도 안 들은 아티스트·곡, 기록이 그 기간부터면 null) + 연속 청취일(`streak`) + 들은 날.
- 취향 라벨(소리 분석 없음): ① 반복 비율 = 1-(서로 다른 곡/재생) → 반복 감상형·균형형·탐색형, ② 하루별 청취량 고름(정규화 엔트로피) → 꾸준한·고르게 듣는·몰아 듣는, ③ 새 아티스트 재생 비율 → 새 음악 탐험·익숙한 음악 위주, ④ 시간대(새벽·오전·오후·저녁밤) 점유율 40% 이상이면 "○○ 리스너", 아니면 "하루 종일 듣는 리스너".
  기준값은 `period_report.THRESHOLDS` (주·월·연·전체 따로; 구간 길이로 종류를 고름 `WEEK_MAX_DAYS`=10, `MONTH_MAX_DAYS`=62, 기간 선택이 "전체"면 전체 기준). 재생이 30회 미만이면 보류(`MIN_PLAYS`). 기준값은 사용자 실제 데이터의 월별 분포를 보고 잡았으니(매달 같은 라벨이 되지 않게) 기록이 달라지면 이 표만 고치면 된다.
- 테스트 `tests/test_period_report.py` (합성 데이터). 아직 안 한 것: 월간·주간 리포트를 별도 화면/이미지로 만들기(사용자가 원치 않아 접음), 라벨을 공유 이미지에 넣기.

### 작업 18. AI 분석용 프롬프트 개편 — ✅ 끝남 (2026-12-06, 커밋 전 사용자 확인 대기)
- 데이터 구역 "AI 분석용 프롬프트 생성"(`analysis/ai_prompt.py` 전체 기간, `ai_prompt_period.py` 주·월·연 비교, `selection.py` 고른 항목)을 지금 데이터 기준으로 고쳤다.
- 옛 표기: "제 Last.fm 청취 기록" → `DATA_INTRO`(스크로블 + Apple 재생 로그), 태그 출처 → `TAG_BASIS`, "Taste 탭" 안내 → `NO_TAGS`, 기록 출처 줄은 `source_note`(A·L·B·M 모두).
- 전체 기간 프롬프트: 1절에 "데이터 신뢰도"(출처 비율, 곡 길이·태그·발매연도를 아는 비율, 일부만 있는 달), 2절은 재생 순위에 청취 시간 열을 붙이고 시간 순위에만 있는 항목은 한 줄,
  3절은 마지막 달이 일부만 있으면 "마지막으로 다 찬 달"과 나란히, 4절 장르 순위는 월(12개월 초과면 분기)별 상위 3개 태그와 비중,
  5·6절은 기간이 8주(`RECENT_WEEKS`x2)보다 짧으면 생략, 7절 "새로 만난 음악"은 전체 기록 기준(`history`)으로 처음 여부를 보고 월별 '그달 처음 들은 곡' 재생 비중을 싣는다,
  시간대는 스파크라인 + 4구간, 요일은 한 줄. 8절은 앨범 발매연도(`main._year_lookup`, `decades.build_decades`)로 연대별 재생과 "들은 해 - 발매연도" 구간 비중 (연도 아는 재생 70% 미만이면 '불확실').
- 맨 끝에 "이미 들어 본 아티스트"(전체 기록 3회 이상, 재생 많은 순 150명, `known_artists_block`)를 붙이고 추천(D)에서 빼라고 한다 (기간 비교 프롬프트도 같음). 전체 기간 C 에 새벽 재생 안내를 넣었다.
- 테스트 `tests/test_ai_prompt.py`. `tests/golden/tz_seoul.json` 의 프롬프트 해시 11개를 다시 뽑았다 (이유는 `test_timezone_golden.py` 독스트링). 하니스는 `main._year_lookup` 도 빈 캐시로 바꾼다.
- 기준값은 `ai_prompt.py` 위쪽 상수(`RECENT_WEEKS`, `TAG_RANK_TOP`, `TAG_RANK_MAX_MONTHS`, `KNOWN_ARTISTS_MAX`, `KNOWN_ARTISTS_MIN_PLAYS`, `RELEASE_GAPS`).

### 작업 19. 탑스터 (앨범 커버 격자 이미지) — ✅ 구현 끝 (2026-12-06, 커밋 전)
- 계획·결정·확인 결과는 `docs/topster-plan.md` (안 1 미리보기+설정 패널, 별도 8번째 탭, 개인 최애 프리셋 없음, 장르는 앨범 태그, 14·15절에 단계 C·추가 요청). 단계 A·B·C·D 모두 끝.
- 백엔드: `analysis/topster.py`(프리셋 top·genre·decade·artist, 정렬 = 재생 수 → 처음 들은 날 → 정규화 이름, `metric=time` 이면 청취 시간이 먼저), `topster_store.py`(`data/topsters.json`; 칸 간격은 숫자 %, 글자 크기 %), 엔드포인트 `GET /api/topster/presets|candidates|saved`, `POST /api/topster/resolve|saved`, `DELETE /api/topster/saved`.
- 프런트: `topsterCanvas.ts`(순수 그리기, 이름 열은 자르지 않음), `Topster.tsx`, 8번째 탭, 앨범 상세 "＋ 탑스터에 추가".
- 새 외부 호출(승인됨): ListenBrainz `metadata/release_group/?inc=tag` → `backend/cache/album_tags.json` (`listenbrainz_meta.fill_album_tags`). 사용자가 `fill_from_listenbrainz.py --full` 을 돌려 1,194장을 채웠다.
- **남은 확인 (사용자 손으로)**: 실제 iPhone Safari(큰 이미지 자동 축소), "복사" 버튼, "커버 지정" 창, "직접" 날짜 기간, 끌어서 놓기. 10×10 첫 로딩은 커버를 외부에서 받아 1분쯤 걸린다 (이미지 프록시는 서버 디스크 캐시가 없고 브라우저 캐시만 쓴다 — 필요하면 프록시에 디스크 캐시를 두는 것이 후속 작업 후보).
- 제안만 하고 만들지 않음: 리플레이·연말 요약의 "올해의 앨범 탑스터 만들기" 진입점, 랭킹 행·검색 결과에서의 "탑스터에 추가"(지금은 앨범 상세와 탑스터 탭 안의 검색만).

### 작업 20. MusicBrainz 앨범 직접 지정 (커버·연도가 엉뚱한 앨범으로 잡힐 때) — ✅ 구현 끝 (2026-12-06, 커밋 전)
- 원인과 설계는 `docs/topster-plan.md` 15절. 앨범 상세 "고급"에 주소·ID 를 적으면 `data/rules/album_mbid.txt` 에 저장하고 커버(CAA)와 발매 연도를 그 ID 로 정한다. `backend/app/album_mbid.py`, `GET/POST /api/album-mbid`, `config/defaults/album_mbid.txt`(형식 설명만), `rules.RULE_FILES` 에 등록.
- 남은 것(제안): 비슷한 모호함이 있는 앨범은 연도 캐시의 `ambiguous` 가 30개(셀프 타이틀·리이슈 많은 앨범) — 앨범 연도 화면에서 이 목록을 모아 보여 주고 거기서 바로 ID 를 지정하게 하면 편하다. 앨범 태그(장르)도 지정한 ID 로 받는 것은 하지 않았다.
- 별개: 기록의 "The Beatles (White Album) (Super Deluxe Edition)"(6회)은 "The Beatles"(227회)에 병합돼 있지 않다 — "앨범 이름 맞추기"로 사용자가 고를 일.

### 작업 14. ZIP 으로 받은 사용자의 업데이트 (제안 — 사용자 확인 대기)
- 사용자 요청: "zip 으로 다운 받는 사람도 고려하고 싶다". 지금 업데이트 버튼은 `git pull origin main` 이라 git 저장소가 아니면 동작하지 않는다.
- 제안: git 저장소면 지금처럼 `git pull`, 저장소가 아니면 버튼 대신 "새 버전이 있어요, 여기서 받으세요" 링크(릴리스 페이지)만 보여 준다. 새 버전 확인은 이미 `VERSION` 으로 하고 있어 그대로 쓴다. 사용자 데이터(`data/`, `.env`)는 ZIP 을 새로 풀어도 남도록 폴더를 지우지 말고 덮어쓰라고 안내한다. (작업 5 로 규칙 파일이 `data/rules/` 에 모여 있어 도움이 된다.)
- 아직 사용자가 이 절충안을 확인하지 않았다. 또 다른 브랜치에서 작업 중에 업데이트 버튼을 누르면 main 을 합치려 하는 문제(작업 2 메모)도 같이 고친다.

### 메모: Windows 대비 (사용자 답변: 지금은 mac 전용, Windows 도 고려 중)
- 지금은 README 에 "맥 기준"임을 밝힌다. 이식할 때 볼 곳: `start.command`(bash, `ipconfig getifaddr` 는 맥 전용) → Windows 용 시작 방법, 잠금 `csv_backup.data_lock`(`fcntl` 이 없으면 잠금 없이 진행하게 이미 되어 있음), 파이썬 가상환경 경로(`.venv/bin/python` → `.venv\Scripts\python`), 음악 앱 XML 내보내기 안내(맥 음악 앱 기준 문구).

## 3. 사용자 답변 기록 (2026-12-03) 과 남은 질문

리뷰 6절의 질문에 대한 답. 작업 9·10·11 전에 다시 확인한다.
1. 가짜 스크로블의 원인이 iOS Last.fm 앱의 "Scan & submit" 뿐인가 → **그렇다고 전달받았다** (아래 3번). 그러면 Apple 로그로 가짜를 판정하는 규칙은 그 기능을 쓰는 사람에게만 켜는 설정이 맞다 (작업 6 의 `log_rules`, 기본값은 지금 켜짐). **새 사용자 기본값을 끌지는 아직 정하지 않았다.**
2. 배포 대상이 macOS 전용인가 → **지금은 mac 전용이고 Windows 도 고려 중.** (위 "메모: Windows 대비")
3. Apple 로그의 "과거 구간 가짜 반복"은 어떤 모양이었나 → 사용자는 몰라서 **다른 곳에서 정리한 답변을 전달했다.** 요지(코드 주석 기준이라고 함):
   - 가짜 반복은 **Apple 로그가 아니라 Last.fm(L) 쪽 기록**에서 생긴 것이다 ("Apple 로그에 섞인다"는 표현은 부정확).
   - 원인: iOS Last.fm 앱의 "Scan & submit scrobbles manually". Apple 라이브러리의 누적 재생 횟수만큼 같은 곡을 복제해 제출하고, 없는 시각을 **곡 길이만큼씩 이어 붙여** 채운다 → 같은 곡이 연속으로 나오고 간격이 곡 길이(±2초)와 같다.
   - Apple 로그(`PLAY_END`)에는 그날 대응하는 재생이 0회이거나 훨씬 적다. 이 불일치가 판정 근거였다. 가짜 행 자체는 L 행이다.
   - 규모: `preprocess.py` 주석에 "2026-09 기준 `log:no_play` 로 지운 6천여 행".
   - **확인되지 않은 것**: 정확한 기간(지금의 `data/preprocess_removed.csv` 에는 6천 행이 남아 있지 않다: `apple:al_double` 2,374행, `log:excess` 90행, `log:no_play` 20행), 백업 비교로 본 6,150행 감소는 다른 정리 작업의 영향이 섞여 근거로 쓰기 어렵다. `fill_apple_gaps.py` 는 "Last.fm 첫 기록 이전 구간은 가짜 반복이 많아 제외"한다고 적혀 있다.
   - Apple 단독에 주는 의미: 이 지문은 Last.fm 앱이 만든 것이라 Last.fm 이 없는 사용자에게는 생기지 않는다 → Apple 단독에서는 간격이 곡 길이와 같아도 지우지 않는 쪽이 맞다 (작업 11 결정에 반영).
4. ~~`config/*.txt` 개인 규칙을 공개 저장소에서 빼도 되나~~ → 빼기로 했다 (작업 5). **남은 질문: 옛 커밋 기록에서도 지울지** (`git filter-repo`, 되돌릴 수 없어서 공개 직전에 정한다).
5. `Play History Daily Tracks.csv` 만 있는 Apple 입력도 지원하나 → **지원한다. 시각이 필요한 화면은 숨긴다.** 지금 구현하지 않고 기록만 한다 (작업 11 의 결정 참고).
6. 업데이트 방식 → 사용자 답: **ZIP 으로 받는 사람도 고려하고 싶다.** 릴리스 기반이 무엇인지는 설명했고, 절충안은 작업 14 (확인 대기).
7. UI 영어화 계획이 있나 → **있다 (하고 싶다).** 작업 13.

## 4. 참고: 운영 중 알아 둘 것

- ListenBrainz 매핑은 청취를 받은 뒤 시간이 지나서 붙는다. 지금 약 9,500개 청취가 매핑 없음이다. 가끔 `.venv/bin/python scripts/fill_from_listenbrainz.py --full` 로 전체를 다시 보면 커버·길이·태그가 더 채워진다 (약 3분).
- MusicBrainz 이름 검색 대체 경로는 초당 1회라 느리다. 새로고침마다 소량(`FILL_LIMIT`, `TAG_FILL_LIMIT`)만 채운다.

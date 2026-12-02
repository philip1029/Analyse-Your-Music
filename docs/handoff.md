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

### 작업 10. 기능 통합 (중점 A, 큼, 결정 필요)
- 리뷰 3-2절 기능 정리표대로 내보내기(범위 × 형식) 하나, 공유 하나, 기록 정리 한 화면, 추천과 다시 듣기 합치기.
- 디자인 시안이 `docs/design-proposal*.html`(커밋 안 됨, 로컬에만 있음)에 있다. **어느 시안으로 갈지 사용자에게 먼저 묻는다.**

### 작업 11. Apple 기록만으로 시작하기 (중점 C, 큼)
- 리뷰 3-4절의 단계 1~8 을 그대로 따른다 (`PRIMARY_SOURCE=lastfm|apple`, `scripts/import_apple.py`, 증분 가져오기 원장, 파이프라인 분기, 나중에 Last.fm/ListenBrainz 연결).
- 작업 4(필수 열 검사)와 작업 8(골든 테스트)이 먼저 있어야 안전하다.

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
    다양화 아이디어(모두 규칙 기반): 색 단어 묶음, 계절 단어를 실제로 그 계절에 들었는지, 숫자가 든 제목, 아티스트·앨범 이름의 단어. 고정 임계값(`MIN_*`)은 데이터 크기에 비례하게 바꾼다.
  - 상위 10위 목록이 리포트 카드(`report_card.py`), 리플레이 스토리, 음악 순위에 따로 있다 → 기간 리포트 계산 하나로 합치고 화면은 보여 주는 방식만 다르게.
  - 추천 앨범(`recommend.py`)과 "다시 들을 만한 것"을 하나로 (추천 규칙은 유지).
- **방향**: 숫자에는 비교 기준(평소·작년 이맘때·내 평균)을 붙이고, 아는 비율이 낮은 값(시간·장르·연대·국가)은 같은 규칙으로 흐리게 또는 "추정" 표시를 한다
  (`analysis/decades.py` 의 `RELIABLE_COVERAGE = 0.7` 을 공용 기준으로).
- **권장 순서**: 12-2 → 12-3·12-4 → 12-6 → 12-5·12-8 → 12-9 → 12-1(후순위). 12-7 은 보류. 작업 8(골든 테스트)이 있으면 더 안전하다.

> 프롬프트: "CLAUDE.md 와 docs/handoff.md 작업 12 를 읽고, 12-N 하나만 진행해 줘. 바꾸기 전에 지금 계산 방식과 바꿀 방식을 실제 함수 이름과 함께 보여 주고, 화면에서 무엇이 달라지는지 예시 숫자로 설명해 줘. 내가 확인한 다음에 고쳐."

## 3. 사용자에게 답을 받아야 하는 질문

리뷰 6절의 질문이 아직 답이 없다. 특히 작업 5·9·10·11 전에 확인한다.
1. 가짜 스크로블의 원인이 iOS Last.fm 앱의 "Scan & submit" 뿐인가 (로그 규칙을 설정으로 끌 수 있게 할지).
2. 배포 대상이 macOS 전용인가.
3. Apple 로그의 "과거 구간 가짜 반복"은 어떤 모양이었나.
4. ~~`config/*.txt` 개인 규칙을 공개 저장소에서 빼도 되나~~ → 빼기로 했다 (작업 5). 남은 질문: 옛 커밋 기록에서도 지울지 (`git filter-repo`).
5. `Play History Daily Tracks.csv` 만 있는 Apple 입력도 지원하나.
6. 업데이트 방식을 `git pull` 로 유지하나, 릴리스 기반으로 바꾸나.
7. UI 영어화 계획이 있나.

## 4. 참고: 운영 중 알아 둘 것

- ListenBrainz 매핑은 청취를 받은 뒤 시간이 지나서 붙는다. 지금 약 9,500개 청취가 매핑 없음이다. 가끔 `.venv/bin/python scripts/fill_from_listenbrainz.py --full` 로 전체를 다시 보면 커버·길이·태그가 더 채워진다 (약 3분).
- MusicBrainz 이름 검색 대체 경로는 초당 1회라 느리다. 새로고침마다 소량(`FILL_LIMIT`, `TAG_FILL_LIMIT`)만 채운다.

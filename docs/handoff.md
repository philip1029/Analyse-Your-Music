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

### 작업 4. Apple 파일 일반화 (중간)
- **왜**: 라이브러리 XML 이름이 `전체.xml`(한국어 macOS)로 고정이라 영어(`Library.xml`)·일본어 macOS 사용자는 곡 길이·로컬 재생·아티스트 보강이 **조용히** 빠진다. Play Activity CSV 에 필요한 열이 없으면 `row.get()` 이 `None` 이라 0건이 조용히 만들어진다.
- **어디**: `backend/app/env_config.py:13`(`library_xml` 이름 목록), `scripts/build_apple_sessions.py`, `scripts/detect_fake_scrobbles.py`, `scripts/preprocess.py`, `scripts/fill_local_plays.py`.
- **할 일**: 이름 목록을 넓히고, 그래도 없으면 폴더 안 `.xml` 중 plist 에 `Tracks` 키가 있는 파일을 찾는다. Play Activity 필수 열(`Event Type`, `Event Start Timestamp`, `Song Name`, `Play Duration Milliseconds`, `Media Duration In Milliseconds`)이 없으면 어떤 열이 없는지 알려 주고 멈춘다. 데이터 구역 체크리스트에 "XML 을 찾지 못함"을 보여 준다.
- **주의**: 실제 Apple 파일은 저장소에 없다(개인 정보). 합성 파일로 테스트한다.

> 프롬프트: "CLAUDE.md 와 docs/handoff.md 작업 4 를 읽고 진행해 줘. 합성 XML·CSV 로 테스트를 먼저 만들고 고쳐 줘."

### 작업 5. 개인 규칙과 기본값 분리 (중간, 결정 필요)
- **왜**: `config/*.txt` 9개(아티스트 병합·별칭·연도·사진 이름·추천 등)에 지금 사용자의 개인 규칙이 들어 있고 git 에 올라가 있다. 다른 사용자에게 내 규칙이 적용되고, 업데이트(`git pull`) 때 충돌한다.
- **할 일(제안)**: `config/defaults/`(배포용, 비어 있거나 범용) + `data/rules/`(사용자용, gitignore)로 나누고 "기본 → 사용자" 순으로 읽는다. `artist_canonical.txt` 는 생성물이므로 `data/` 로. 지금 파일들은 한 번 `data/rules/` 로 옮겨 준다.
- **먼저 사용자에게 물을 것**: 개인 규칙을 공개 저장소에서 빼도 되는지, 옮기는 시점.
- **주의**: 이 파일들을 읽는 곳이 백엔드·스크립트에 흩어져 있다 (`grep -rn "config/" backend scripts`). 읽기 경로를 한 모듈로 모은다.

### 작업 6. 파이프라인 기준값을 설정 파일로 (작음~중간)
- 리뷰 3-3절의 "설정으로 빼야 할 값"(`CLASH_TOLERANCE`, `DURATION_TOLERANCE`, `CONTEXT_SECONDS`, 로그 규칙 on/off, `dedupe_apple_twins --max-gap`, `fill_apple_gaps` 창, 백업 보관 기간 등)을 `config/pipeline.txt`(`키 = 값`) 하나로 모은다. 스크립트는 기본값 → 파일 값 순으로 읽는다. **기본값은 지금 값 그대로** 둬서 결과가 바뀌지 않게 한다.

### 작업 7. 작은 무결성 수정 묶음
- `normalize_artists.py`·`normalize_titles.py`: 통일 후 키가 겹치면 `SystemExit` 로 전체가 멈춘다 → 겹치는 행만 건너뛰고 보류 목록에 남긴다.
- `csv_backup.py`: 백업을 개수(5개)만으로 지운다 → 개수 + 기간(예: 30일) 기준, 같은 초에 만든 백업이 덮어쓰지 않게 이름에 일련번호.
- `detect_fake_scrobbles.py`: Apple 재생 수를 곡명만으로 센다 → `(정규화 아티스트, 곡명)` 우선.

### 작업 8. 회귀 안전망 (배포 전 필수)
- 합성 L+A+M CSV 로 전체 파이프라인(전처리 → 아티스트·제목 통일 → 이중 기록 정리)을 돌린 결과의 해시를 고정하는 **골든 테스트**.
- 엔드포인트 스모크 테스트: 빈 CSV, 500행, L=0(Apple 만) 데이터로 모든 GET 엔드포인트가 오류 없이 응답하는지 `TestClient` 로 순회.
- 작업 3·5·6 처럼 넓게 고치는 작업 **전에** 만들어 두면 좋다.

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
4. `config/*.txt` 개인 규칙을 공개 저장소에서 빼도 되나 (작업 5).
5. `Play History Daily Tracks.csv` 만 있는 Apple 입력도 지원하나.
6. 업데이트 방식을 `git pull` 로 유지하나, 릴리스 기반으로 바꾸나.
7. UI 영어화 계획이 있나.

## 4. 참고: 운영 중 알아 둘 것

- ListenBrainz 매핑은 청취를 받은 뒤 시간이 지나서 붙는다. 지금 약 9,500개 청취가 매핑 없음이다. 가끔 `.venv/bin/python scripts/fill_from_listenbrainz.py --full` 로 전체를 다시 보면 커버·길이·태그가 더 채워진다 (약 3분).
- MusicBrainz 이름 검색 대체 경로는 초당 1회라 느리다. 새로고침마다 소량(`FILL_LIMIT`, `TAG_FILL_LIMIT`)만 채운다.

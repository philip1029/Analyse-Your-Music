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

### 작업 3. 시간대 설정 (중간, 파일 많음)
- **왜**: `Asia/Seoul`·`KST` 가 백엔드·스크립트·프런트 27개 파일에 고정돼 있다. 다른 시간대 사용자는 하루·요일·시간대 분포가 조용히 틀린다.
- **할 일**: `.env` `TIMEZONE`(기본: 시스템 시간대, 지금 사용자는 `Asia/Seoul`) 하나를 두고, 변환은 새 모듈 `backend/app/timeutil.py` 한 곳에서만 한다. 프런트(`frontend/src/format.ts` 등)는 서버가 준 시간대나 "오늘" 날짜를 쓴다.
- **주의**: 지금 사용자의 결과가 **바뀌면 안 된다**. 먼저 `grep -rn "Asia/Seoul\|KST" backend scripts frontend/src` 로 목록을 만들고, 바꾸기 전후로 주요 API 응답(히트맵, 시간대, 요일, 오늘의 추천 날짜)이 같은지 비교하는 테스트를 만든다. 캐시 파일에 날짜 문자열이 들어가는 곳이 있는지 확인한다.

> 프롬프트: "CLAUDE.md 와 docs/handoff.md 작업 3 을 읽고 진행해 줘. 먼저 시간대가 고정된 곳 목록과 바꿀 계획을 보여 주고, 내가 확인한 다음에 고쳐. 지금 KST 결과가 하나도 바뀌지 않는다는 걸 테스트로 보여 줘야 해."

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

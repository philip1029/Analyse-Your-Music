# Analyse Your Music — 작업 규칙 (AI 코딩 도우미용)

개인 청취 기록(Last.fm·ListenBrainz 스크로블 + Apple Music 재생 로그)을 분석하는 로컬 웹앱이다.
백엔드는 FastAPI(`backend/app`), 정리 파이프라인은 `scripts/`, 프런트는 React + TypeScript(`frontend/`)다.
**남은 작업 목록과 작업별 프롬프트는 `docs/handoff.md`**, 전체 리뷰와 처리 현황은 `docs/project-review-2026-12-02.md` 에 있다.

## 실행 환경

- 파이썬은 반드시 `.venv/bin/python` 을 쓴다. 시스템 `python3` 에는 패키지가 없다 (PEP 668).
- 테스트: `.venv/bin/python -m unittest discover -s tests` (580개 이상, 30초 안팎). **테스트는 네트워크를 쓰면 안 된다.**
  `requests`, `app.musicbrainz.MusicBrainz`, ListenBrainz 요청 함수를 가짜로 바꿔서 테스트한다 (`tests/test_musicbrainz_fallbacks.py`, `tests/test_listenbrainz_meta.py` 참고).
  외부 연결이 0건인지는 `socket.socket.connect` 를 막고 전체 테스트를 돌려 확인한다.
- 회귀 안전망: `tests/test_endpoint_smoke.py`(모든 GET 엔드포인트를 빈·없음·700행·Apple 만 데이터로 순회), `tests/test_pipeline_golden.py`(전처리→통일→이중 기록 정리 결과 고정), `tests/test_timezone_golden.py`(분석 결과 고정). 규칙을 일부러 바꿔서 고정값이 달라지면 하니스(`tests/*_harness.py`)로 다시 뽑고 이유를 커밋 메시지에 적는다. 새 GET 엔드포인트는 스모크 테스트가 자동으로 부른다.
- 프런트 타입 검사: `cd frontend && npx tsc --noEmit -p tsconfig.app.json`
- 앱 실행: `./start.command` (백엔드 8000, 프런트 5173). 기본으로 같은 Wi-Fi의 폰에서도 접속된다 (이 컴퓨터에서만: `./start.command --local`). 폰 전용 실행 명령은 없다. 코드를 고친 뒤에는 서버를 다시 켜야 반영된다.

## 데이터 안전 (가장 중요)

- `data/*_scrobbles.csv` 가 사용자의 유일한 청취 기록이다. **직접 고치지 말고** 정리 스크립트의 규약을 따른다:
  - 기본은 dry-run, `--apply` 일 때만 쓴다.
  - 쓰기 전 `csv_backup.make_backup(path, "<종류>")` (.gz 백업), 쓰기는 `preprocess.write_csv_atomic` (원자적), 바꿀 게 없으면 아무것도 쓰지 않는다.
  - CSV 를 읽고-고치고-쓰는 동안 `csv_backup.data_lock()` 을 잡는다 (서버와 스크립트가 동시에 고치지 않게).
  - 바뀐 행은 행 단위 로그 CSV 에 남기고, 지운 행은 `data/preprocess_removed.csv` 같은 원장에 남겨 되살릴 수 있게 한다.
- 데이터를 내보내거나 외부 서비스(ListenBrainz 등)에 올리기 전에 **데이터 자체를 먼저 검증**하고, 찾은 수정은 자동 파이프라인에도 넣는다.
- 데이터 삭제, ListenBrainz 업로드·초기화처럼 되돌리기 어려운 일은 사용자에게 먼저 묻는다. ListenBrainz 업로드는 사용자가 웹에서 직접 한다.

## 시간대

- 하루·요일·시간대·월을 가르는 계산은 **`backend/app/timeutil.py` 한 곳**에서만 한다 (`.env` `TIMEZONE`, 없으면 이 컴퓨터의 시간대). 백엔드·스크립트에 `Asia/Seoul`, `KST`, `timedelta(hours=9)` 를 새로 쓰지 않는다. 프런트는 `frontend/src/tz.ts` (서버가 `/api/config` 로 준 시간대)를 쓴다.
- 서울 기준 기대값을 쓰는 테스트는 `import seoul_tz` (tests/) 로 시간대를 고정한다. 서울 결과가 바뀌지 않았는지는 `tests/test_timezone_golden.py` 가 지킨다 (고정값을 고칠 때는 이유를 적는다).
- 기록 파일의 열 이름(`kst_time`, `by_day_kst` 등)은 옛 로그와의 호환을 위해 그대로 둔다. 값은 설정한 시간대를 따른다.

## 판정 원칙

- 앱은 배포될 예정이다. 파이프라인 판단은 **규칙 기반(결정적)만** 쓰고 AI·LLM 을 쓰지 않는다. 기준값은 상수나 설정으로 드러낸다.
- `source` 열: `L` = Last.fm, `B` = ListenBrainz, `A` = Apple 재생 로그, `M` = 로컬 파일 재생 추정. 기준 기록은 `L`·`B` 다 (`scripts/sources.py`의 `BASELINE_SOURCES`).
  - 표기: **앨범·아티스트 이름은 MusicBrainz 에 등록된 이름을 기준으로 한다** (사용자 결정 2026-12-04). 스크로블 표기와 다르면 "앨범 이름 맞추기"(`backend/app/album_registry.py`)로
    등록된 이름을 찾아 규칙 파일(`data/rules/artist_merge.txt`, `title_merge.txt`)에 남기고, 정리 스크립트가 적용한다. 곡 제목은 아직 스크로블(L/B) 표기를 우선한다
    (곡 단위 MusicBrainz 맞추기는 `docs/handoff.md` 작업 16). Apple 은 근거로 쓴다.
  - 이름을 바꾸는 판단은 사용자가 고른 것만 적용한다 (이름이 정규화해서 같을 때만 자동으로 맞다고 본다). 후보가 하나라고 모두 자동 적용하지 않는다.
  - 같은 재생이 A 와 L 로 두 번 들어간 경우 **A 를 남기고** L 을 지운다 (`scripts/dedupe_al_doubles.py`, 새로고침 파이프라인에 포함).
  - **L 만 있는 행은 진짜 기록이다** (Apple Music 에 없는 곡을 직접 올려 들은 것). 지우지 않는다.
- 이름 비교는 정규화(NFKC, 소문자, 글자·숫자만, 라틴 악센트 제거)해서 **같을 때만** 맞다고 본다. 비슷한 다른 곡을 고르지 않는다. 모르면 보류한다(추측 금지).

## 외부 서비스

- **Last.fm API 는 2026-12-01부터 Pro 전용**이다 (오류 33). 오류 10/26/33 을 받으면 "데이터 없음"으로 캐시하지 말고 대체 경로로 넘어간다.
- 곡 길이·앨범 커버·장르 태그를 채우는 순서: 캐시 → ListenBrainz 매핑(`backend/app/listenbrainz_meta.py`, `scripts/fill_from_listenbrainz.py`)
  → Last.fm(키가 있고 쓸 수 있을 때) → MusicBrainz 이름 검색 / Cover Art Archive (`backend/app/musicbrainz.py`).
- MusicBrainz: 초당 1회(프로세스 전체 공용 잠금 `GAP=1.1`), User-Agent 필수. 503 은 다시 시도하고, 그래도 안 되면 캐시하지 않는다.
- ListenBrainz: User-Agent 필수, `X-RateLimit-*` 헤더를 지킨다 (`scripts/fetch_listenbrainz.request_json` 재사용).
- 커버 이미지는 `backend/app/lastfm/image_proxy.py` 의 허용 호스트 목록을 거친다. 새 이미지 호스트를 쓰면 목록에 넣는다.
- 캐시 키 규칙을 바꾸지 않는다: `lastfm/client._slugify`(태그), `lastfm/durations.cache_key`(곡 길이), `lastfm/album_art._cache_path`(커버).

## 비밀·개인 정보

- `.env` 에 `LISTENBRAINZ_TOKEN`, `LASTFM_API_KEY` 등이 있다. **출력·로그·커밋·테스트 픽스처에 넣지 않는다.** 커밋 전에 diff 에서 토큰 문자열을 검사한다.
- `data/`, `예시/`, Apple 내보내기 파일, 개인 청취 CSV 는 커밋하지 않는다. 사용자 규칙(아티스트·제목 병합, 앨범 연도, 별칭 등)은 `data/rules/` 에 있고(gitignore) 경로는 `backend/app/rules.py` 의 `rules.path()` 하나로만 구한다. `config/defaults/` 는 형식 설명(주석)과 범용 기본값만 담는 배포용이라 개인 규칙을 넣지 않는다 (`tests/test_rules.py` 가 지킨다).

## 코드 스타일

- 주석·독스트링·화면 문구·오류 메시지는 한국어로, 기존 파일의 말투와 형식을 따른다. 커밋 메시지는 영어 `feat:` / `fix:` 형식이다.
- 스크립트는 `--json` 이면 마지막 줄에 결과 JSON 한 줄을 출력한다 (서버가 그 줄을 읽는다). 종료 코드 0 = 성공.
- 새 동작에는 합성 데이터로 단위 테스트를 붙인다. 고친 리뷰 항목은 `docs/project-review-2026-12-02.md` 0절 처리 현황 표와 `docs/handoff.md` 를 갱신한다.
- 커밋하지 않을 파일: `예시/`, `docs/design-proposal*.html`, `docs/project-review-prompt.md`.

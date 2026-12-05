# 레이아웃·구성 정리 계획 (2026-12-05)

`docs/layout-restructure-prompt.md` 의 단계 A(조사 보고)를 미리 해 둔 결과와, Sonnet 이 세션 하나씩 진행할 프롬프트를 모았다.
**각 세션은 이 파일과 `CLAUDE.md` 만 먼저 읽으면 된다.** `layout-restructure-prompt.md` 의 "지켜야 할 것(2절)·검증(4절)·하지 말 것(5절)"은 모든 세션에 그대로 적용된다.

줄 번호는 2026-12-05 커밋 `f9755c9` 기준이다. 코드가 바뀌었으면 함수 이름으로 다시 찾는다.

---

## 1. 지금 구성 (한 페이지 스크롤, 구역 7개)

`frontend/src/App.tsx` `TABS`(140행). 구역은 `<section id=... className="aym-sec">` 로 위에서 아래로 이어진다. 전역 기간 선택은 `PeriodBar`(1283·1342행), 검색은 `SearchBox`(1270행).

| 구역 | 들어 있는 것 (App.tsx 행) | 비고 |
|---|---|---|
| 요약 `overview` | `ReplayButton`·공유(1346), `OverviewCards`(1349), `Milestones`(1357), `TopCards`(1359), `StyleCard`(1361), `FunFactCard`(1363), `RecommendCard`(1364) | 카드 6종 |
| 청취 `listening` | 요약 문장·`Facts`, `MetricToggle`, 청취 시계, 월별·요일별·연도별 차트 (1377~) | 시계 공유 버튼 |
| 음악 `music` | `DecadeCard`(1459, 안에 `AlbumYearEditor`), `Library`(1460) | Library 안에 순위·좋아요·**기록 정리 도구**·**상세 화면**이 모두 있다 |
| 발견 `discovery` | 신규 수(`CatStat`), 월별 신규 차트, `DiscoveryList`(1519), `ComebackList`(1521) | 발견 방식은 유지하기로 함 |
| 취향 `taste` | 다양성, 장르 분포·월별 변화, **아티스트별 태그 표**(페이지 넘김) | 태그 표는 정리용 표에 가깝다 |
| 레이스 `race` | `RaceTab`(1693) | |
| 데이터 `data` | 청취 시간 요약, 선택 내보내기(`SelectionPanel`), AI 프롬프트, 설정, `AppleFiles`, 데이터 상태 | |

`Library.tsx` 안의 화면(`View`, 62행): `top`(Top 10) · `list`(종류별 순위) · `favorites` · `covers` · `artists`(아티스트 누락) · `registry`(앨범 이름 맞추기) · `merge` · `artist` · `album` · `track`(상세).
기록 정리 도구 메뉴는 `ToolsMenu`(142행: 병합 / 아티스트 누락 / 앨범 이름 맞추기 / 커버 누락). 상세는 `ArtistView`(585) · `AlbumView`(619) · `TrackView`(675) — 이미 따로 떨어진 함수다.

## 2. 문제 3가지

### 2-1. 상세 화면이 음악 구역 안에만 있다
- 다른 곳에서 누르면 `openInLibrary`(App.tsx 712)가 **음악 구역으로 스크롤해서 Library 를 상세로 바꾼다** → 보던 자리를 잃는다.
- 지금 상세가 열리는 곳: `TopCards`, `SearchBox`, `RecommendCard`, `DiscoveryList`, `ComebackList`, Library 순위 행·좋아요.
- 눌러지지 않는 곳: `Milestones`, `FunFactCard`, `StyleCard`, `RaceTab`, `ReplayStory`, `DecadeCard` 의 대표 앨범, 기록 정리 도구 안의 이름들. (취향의 아티스트별 태그 표: S1에서 이미 연결함)
- 상세 API: `/api/library/artist|album|track` (`backend/app/analysis/library.py` `artist_detail` 104행, `album_detail` 156행, `track_detail` 188행).
  주는 필드: name, artist, album, plays, rank, first_played, last_played, monthly, albums/tracks(+count), duration, seconds/time, source, scrobbles(곡, offset·total), scope_album.

### 2-2. 기록 정리 도구가 세 곳에 흩어져 있다
- 음악 구역 Library `ToolsMenu`: 병합(`ArtistMerge.tsx` `MergeArtists`, `TitleMerge.tsx` `MergeTitles`·`TitlePairing`), 아티스트 누락(`ArtistFix.tsx` `MissingArtists`), 앨범 이름 맞추기(`AlbumRegistry.tsx`), 커버 누락(`CoverFix.tsx` `MissingCovers`·`CoverEditor`).
- 연대별 카드 안: 연도 편집(`AlbumYearEditor`, `DecadeCard.tsx` 189행).
- 취향 구역: 아티스트별 태그 표.

### 2-3. 같은 질문에 답하는 것이 두 곳에 있다
- "가장 많이 들은 것": 요약 `TopCards` ↔ Library `Top 10`.
- "다시 들을 것": 요약 `RecommendCard` ↔ 발견 `ComebackList`.
- 공유·내보내기: 공유 버튼(`Share.tsx` `ShareButton`)이 요약·시계·Top·상세에 따로 있고, 내보내기는 데이터 구역에 선택 CSV·AI 프롬프트(전체/기간/선택)로 나뉘어 있다. Replay 슬라이드 저장, 레이스 영상도 따로 있다.

## 3. 추천 구성

1. **공용 상세 = 오른쪽 서랍(드로어).** 페이지 위에 덮이고 닫으면 보던 자리 그대로다 (한 페이지 스크롤 구조에 맞다).
   데스크톱은 오른쪽 패널(폭 약 480px), 폰(폭 < 768px)은 전체 화면 시트. 주소 해시 `#/artist/<이름>`, `#/album/<아티스트>/<앨범>`, `#/track/<아티스트>/<곡>[/<앨범>]`
   (각 부분 `encodeURIComponent`)로 뒤로 가기·새로고침이 된다. 서랍 안에서 곡 → 앨범 → 아티스트 이동은 서랍 자체의 기록(스택)으로.
   진입점은 하나: `openDetail({ kind, name, artist, album })` (React context). 키는 (아티스트, 이름, 앨범)으로 구분해 동명이인·같은 제목 다른 앨범이 섞이지 않게 한다.
2. **음악 구역은 보기 전용, 기록 정리는 데이터 구역 한 화면으로.** 데이터 구역 맨 위에 "정리할 것" 요약(아티스트 누락 N · 커버 없음 N · 이름 미등록 N · 연도 없음 N, 0 이면 숨김),
   상단 내비 "데이터"에 숫자 배지. 그 아래 "기록 정리" 탭: 병합 / 앨범 이름 맞추기 / 아티스트 누락 / 커버 / 연도 / 태그. 상세 서랍에서는 해당 탭으로 **연결만** 한다.
3. **공유·내보내기는 역할을 나눈다.** 화면 곳곳의 공유 버튼은 "이것 공유"라 제자리에 두고 작은 아이콘 하나로 모양만 통일한다.
   데이터 구역의 내보내기는 "범위(전체/기간/선택) × 형식(CSV/AI 프롬프트/이미지)" 패널 하나로 합친다.
4. **요약 구역 정리** (4절 결정 사항): 이정표는 숫자 카드 작은 글씨로, Library Top 10 은 없애고 Top 카드 "전체 보기"가 종류별 순위로, 추천 + 다시 들을 만한 것은 추천 카드 하나 + "더 보기".
   청취 스타일·Did you know? 는 그대로 (Did you know? 종류를 늘리고 단어 사실은 유지하기로 한 결정과 맞다).
5. **상세 정보는 싼 것부터.**
   - 내 기록만으로 바로 가능: 올해·작년·전체 재생과 순위, 가장 많이 들은 날, 다시 돌아온 시점(공백 뒤 첫 재생), 앨범의 곡별 재생(완주율), 아티스트의 앨범별 비중, 요일·시간대 분포, 출처 구성(L/B/A/M).
   - 이미 캐시에 있음(새 외부 호출 없음): 발매 연도(album_years), 장르 태그(artist 태그 캐시), 곡 길이, 커버, MusicBrainz 링크.
   - 나중에(계산이 무겁다): 처음 들은 계기(그날 같이 들은 것), 함께 들은 것.
6. **디자인 시안은 다시 고르지 않는다.** 지금 앱이 이미 한 페이지 구조라 시안 C(A+B 합체, 한 페이지)와 같은 방향이다. 지금 스타일(미니멀)을 유지한다. 바꾸고 싶으면 사용자가 따로 말한다.

## 4. 사용자 결정 (2026-12-05 확정: 모두 추천대로)

| # | 결정 | 기본 추천 | 결정 |
|---|---|---|---|
| D1 | 상세를 서랍 / 모달 / 별도 페이지 중 무엇으로 | 서랍 | **서랍** (데스크톱 오른쪽 패널, 폰 전체 화면 시트) |
| D2 | 이정표를 숫자 카드에 흡수 | 흡수 | **흡수** (숫자 카드 아래 작은 글씨 한 줄) |
| D3 | Library 의 Top 10 화면 제거 (요약 Top 카드 → 종류별 순위로 연결) | 제거 | **제거** (음악 구역은 종류별 순위로 바로 시작) |
| D4 | 오늘의 추천 + 다시 들을 만한 것 합치기 (어디에 둘지) | 요약의 추천 카드 하나 + "더 보기" | **합침** (요약 추천 카드 + "더 보기", 발견 구역은 새로 들은 것만) |
| D5 | 취향의 아티스트별 태그 표를 기록 정리 탭으로 옮기기 | 옮김 (상세에도 태그 표시) | **옮김** (취향 구역엔 "태그 반영 비율" 한 줄만) |
| D6 | 상세에 넣을 정보 (3절 5번 목록에서 고르기) | "바로 가능" + "캐시에 있음" 전부 | **"바로 가능" + "캐시에 있음" 전부**. "처음 들은 계기"·"함께 들은 것"은 나중 |

## 5. 세션 계획 (Sonnet, 한 세션에 하나)

모든 세션 공통: 시작할 때 `CLAUDE.md`, 이 파일, `docs/layout-restructure-prompt.md` 2·4·5절을 읽는다. 첫 응답은 계획만(고칠 파일·함수 목록), 내가 확인한 뒤 고친다.
끝나면 전체 테스트 + 프런트 타입 검사를 돌리고, 화면에서 확인한 것 / 못 한 것을 나눠 보고한다. 커밋은 내가 말할 때만.

| 세션 | 범위 | 고칠 파일 (이 밖은 건드리지 않는다) | 완료 기준 |
|---|---|---|---|
| S1 | 서랍 틀 + 상세 꺼내기 (동작 변화 최소) | 새 `DetailDrawer.tsx`·`detail.tsx`(context), `Library.tsx`(`ArtistView`/`AlbumView`/`TrackView` 를 새 파일로 이동), `App.tsx`(`openInLibrary` → `openDetail`) | 지금 상세가 열리던 모든 곳에서 서랍으로 열림, 해시 뒤로 가기, 폰 폭 시트 — **완료 (커밋 `fa2c2ef`)** |
| S2 | 클릭 연결 넓히기 | `Milestones`, `FunFactCard`, `StyleCard`, `Race.tsx`, `ReplayStory.tsx`, `DecadeCard.tsx`, 취향 태그 표 | 2-1 의 "눌러지지 않는 곳"이 모두 서랍을 엶 (Replay 는 슬라이드 넘김과 겹치지 않게) — **완료**. 실제로 한 일: Race 는 일시정지 중에만, Replay 는 서랍이 Replay 위에 뜨고 그동안 멈춤(`DetailDrawer.tsx` z-index), Did you know? 는 서버 `refs`(`fun_facts.py`). `Milestones`(숫자뿐)와 기록 정리 도구 안의 이름(S4)은 제외 |
| S3 | 상세 정보 추가 (D6 에서 고른 것) + MusicBrainz 링크 | `backend/app/analysis/library.py`(또는 새 모듈), `/api/library/*` (필드 **추가만**), 상세 컴포넌트, 새 `mbLink` 헬퍼(`AlbumRegistry.tsx` `mbSearch` 를 옮김) | 합성 데이터 테스트, 스모크 테스트 통과, 정보가 없으면 칸 숨김 — **완료 (커밋 `82e303d`)**. 실제로 한 일: 새 모듈 `detail_extra.py` 가 필드를 추가만 함 (올해·작년 재생과 순위, 가장 많이 들은 날, 다시 돌아온 시점(90일 공백), 요일·시간 분포, 출처, 장르 태그 상위 5, 발매 연도, 앨범 길이, 앨범·곡 비중, 전곡 청취 하한). 캐시는 읽기만 하고 새 외부 호출 없음. MBID 를 저장한 캐시가 없어서 `mbLink` 는 지금 모두 검색 링크(MBID 를 알면 그 페이지로 가는 길은 열어 둠). "처음 들은 맥락"·"같이 들은 곡"은 D6 에서 뒤로 미룸. 앨범 완주율의 분모는 "내가 들은 곡"뿐(외부 트랙 수가 캐시에 없음). 시간대 고정값 lib-* 10개를 필드 추가 이유로 다시 뽑음 |
| S4 | 기록 정리 통합 + "정리할 것" 요약 | 데이터 구역(App.tsx), `Library.tsx` `ToolsMenu` 제거, 각 도구 컴포넌트는 **위치만** 옮김 | 예전에 하던 일을 새 위치에서 모두 할 수 있음 (체크리스트), 쓰기 로직 무변경 — **완료**. 실제로 한 일: 새 `CleanupTab.tsx`(소탭 병합·앨범 이름 맞추기·아티스트 누락·커버·연도·태그, `useCleanupCounts`, `CleanupSummary`), 데이터 구역을 "데이터 \| 기록 정리" 두 탭으로, 내비·독 "데이터"에 배지, 취향의 아티스트별 태그 표를 태그 소탭으로 이동(취향엔 반영 비율 한 줄). 연도 편집기는 `DecadeCard.tsx` 에도 그대로 둠(진입점 두 곳). 개수는 기존 API 4개로 셈. 쓰기 동작은 화면에서 눌러 보지 않음 |
| S5 | 내보내기 통합 | 데이터 구역의 `SelectionPanel`·AI 프롬프트, `Share.tsx` 아이콘 모양 | 범위 × 형식 패널 하나, 기존 내보내기 결과 파일 형식 동일— **완료 (커밋 `a6219ea`)**. 실제로 한 일: 새 `ExportPanel.tsx`(범위 전체·기간·선택 × 형식 AI 프롬프트·CSV)로 데이터 구역의 두 패널을 합침. 요청 주소·본문은 예전과 같음(전체 `/api/ai-prompt`, 기간 `?start&end` 또는 직전 기간 비교 `/api/ai-prompt/period`, 선택 `POST /api/selection/prompt·csv`). CSV 는 선택 범위에서만(전체·기간 CSV 는 없는 기능이라 비활성). 기간을 안 고르면 "기간"은 비활성. `Selection.tsx` 는 담기 UI(`SelectionPicker`)만 남김. `ShareButton` 은 `Share.tsx` 에서 SVG 아이콘 하나로 통일(호출하는 쪽 label 앞 "🖼 "는 떼어 씀, 위치 무변경). 백엔드·테스트 무변경, CSV 파일 내용은 열어 보지 않음 |
| S6 | 요약 구역 정리 (D2~D4) | `OverviewCards`, `Milestones`, `TopCards`, `RecommendCard`, `Comeback.tsx`, `Library.tsx` | 없어진 진입점 없음 | — **완료**. 실제로 한 일: 이정표는 `Milestones.tsx` 가 숫자 카드 아래 작은 글씨 한 줄(스크로블·청취 시간·아티스트)로 바뀌어 `OverviewCards` 안에서 그림. `Library.tsx` 의 Top 10 화면(`TopView`·`TopSection`·`TopRows`, `useRanked` 의 요약 가지)을 지우고 첫 화면을 아티스트 순위로. 다시 들을 만한 것(`ComebackList`)은 발견 구역에서 빼고 `RecommendCard` 의 "다시 들을 만한 것 더 보기"(아티스트·앨범·곡 선택, 기본 앨범)로 합침. `TopCards` 는 "전체 보기"가 이미 종류별 순위로 가서 무변경. 표 밖에서 `App.tsx` 만 최소 수정(`Milestones`·`ComebackList` 렌더·import 삭제, 주석). 없어진 것: Top 10 의 항목별 꾸준함 줄(`ConsistencyLine`) — 꾸준히/몰아 들은 순 목록의 그래프는 남음

S1 → S2 는 순서대로. S3·S4·S5 는 S1 뒤 아무 순서. S6 은 마지막.
`App.tsx` 를 구역별 컴포넌트로 쪼개는 일은 하고 싶으면 S1 전에 **동작 변화 없는 별도 커밋**으로 한다 (`layout-restructure-prompt.md` 5절).

## 6. 세션별 프롬프트 (붙여 넣기용)

공통 머리말 (모든 세션 앞에 붙인다):

```text
CLAUDE.md, docs/layout-restructure-plan.md, docs/layout-restructure-prompt.md 의 2·4·5절을 먼저 읽어 줘.
이번 세션은 plan 5절의 S? 하나만 한다. 표에 적힌 파일 밖은 건드리지 마.
첫 응답에서는 코드를 고치지 말고, 바꿀 파일·함수와 순서를 짧게 보여 줘. 내가 확인하면 진행해.
끝나면 전체 테스트와 프런트 타입 검사를 돌리고, 화면에서 확인한 것과 못 한 것을 나눠서 보고해. 커밋은 내가 말할 때만.
```

- **S1**: "상세 화면을 오른쪽 서랍으로 옮겨 줘 (plan 3절 1번). 지금 `Library.tsx` 의 ArtistView/AlbumView/TrackView 를 새 파일로 꺼내 그대로 쓰고, 보이는 내용은 바꾸지 마. `openInLibrary` 를 쓰던 곳은 모두 `openDetail` 로 바꿔서 음악 구역으로 스크롤하지 않게 해. 주소 해시로 뒤로 가기가 되게 하고, 폰 폭에서는 전체 화면 시트로."
- **S2**: "plan 2-1 의 '눌러지지 않는 곳' 목록을 모두 `openDetail` 로 연결해 줘. 이름이나 커버를 누르면 열리게 하고, 기존 클릭 동작(슬라이드 넘김, 레이스 재생 등)과 겹치는 곳은 어떻게 할지 먼저 제안해."
- **S3**: "plan 4절 D6 에서 고른 상세 정보만 추가해 줘. 백엔드는 `/api/library/*` 응답에 필드를 추가만 하고 기존 필드는 바꾸지 마. 계산마다 합성 데이터 테스트를 붙이고, 새 외부 호출은 만들지 마 (캐시에 있는 것만). MusicBrainz 링크는 공용 `mbLink` 로 — MBID 를 알면 해당 페이지, 모르면 검색."
- **S4**: "기록 정리 도구를 데이터 구역의 '기록 정리' 탭 하나로 옮기고, 맨 위에 '정리할 것' 요약(개수, 0 이면 숨김)과 내비 배지를 만들어 줘 (plan 3절 2번). 도구 컴포넌트는 위치만 옮기고 쓰기 로직은 건드리지 마. 옮기기 전후로 '예전에 할 수 있던 일' 체크리스트를 만들어서 하나씩 확인해."
- **S5**: "데이터 구역의 선택 내보내기와 AI 프롬프트(전체/기간/선택)를 '범위 × 형식' 패널 하나로 합쳐 줘. 만들어지는 CSV·프롬프트 내용은 지금과 같아야 해. 곳곳의 공유 버튼은 위치는 그대로 두고 아이콘 모양만 통일해."
- **S6**: "plan 4절 D2~D4 결정대로 요약 구역을 정리해 줘. 없애는 화면이 있으면 그 화면으로 가던 버튼·링크가 모두 새 위치로 가는지 확인해."

# 탑스터(Topster) 기능 — 단계 A 조사·제안 (2026-12-06)

> 코드는 아직 고치지 않았다. 결정 4가지는 받았고(11절), **앨범 태그를 새로 받는 외부 호출의 세부(12절)만 한 번 더 확인**한 뒤 단계 B(백엔드)로 간다.
> 숫자는 이 컴퓨터의 실제 데이터로 센 개수만 적었다 (이름은 적지 않음).

## 0. 먼저 알아야 할 것 (요청과 현실이 다른 곳)

| # | 발견 | 영향 |
|---|---|---|
| 1 | **좋아요(♥)는 곡 단위**다 (`favorites.json` = `{artist, track, added}`, `analysis/favorites.py`). "♥ 한 앨범"은 없다. 지금 ♥ 11곡 → 서로 다른 앨범 11개 | "개인 최애" 프리셋의 뜻을 정해야 한다 (결정 ③) |
| 2 | **장르 태그는 아티스트 단위**다 (`backend/cache/artists/<아티스트>.json`, 앨범 태그 캐시 없음). 아티스트 1,370명 중 1,145명(84%)이 태그를 가짐 | 장르별 탑스터 = "그 장르 아티스트의 앨범". 화면에 한계를 적는다 (결정 ④) |
| 3 | 이미지 공유의 "한 진입점"은 아직 없다. `ExportPanel`(데이터 구역)은 **CSV·AI 프롬프트만** 다루고, 이미지는 `Share.tsx` 의 `ShareButton`이 곳곳에서 대화상자를 연다 | "같은 진입점 아래"가 곤란 → 위치를 고른다 (결정 ②) |
| 4 | 커버는 새 호스트가 필요 없다. 허용 목록(`image_proxy.ALLOWED_HOSTS`: lastfm-img, coverartarchive.org, archive.org, `*.dzcdn.net`)과 직접 올린 커버(`/api/cover-file`, 우리 서버)가 이미 `Share.tsx` `imageSrc()` 로 처리된다 | `image_proxy.py` 수정 없음 |
| 5 | **iPhone Safari 캔버스는 약 1,677만 픽셀(4096²)까지**다. 10×10 · 칸 400px 은 4000×4000(1600만)이고 이름 열이 붙으면 넘는다 | 터치 기기는 상한을 두고 칸 크기를 자동으로 낮춘다 (상수 `MAX_CANVAS_PIXELS`) |
| 6 | 순위 목록(`ranked_page`)은 동점 순서가 `value_counts` 에 맡겨져 있어 결정적이라고 보장되지 않는다 | 탑스터는 자체 정렬: (재생 수 ↓, 처음 들은 날 ↑, 정규화한 앨범 이름, 정규화한 아티스트 이름) |

## 1. 앨범 단위 데이터가 어디서 오나

| 정보 | 출처 (파일·함수) | 상태 / 한계 |
|---|---|---|
| 앨범 정체(키) | `analysis/keys.py` `resolve_all(df,"album")` → (키 `대표아티스트 - 표시이름`, 대표 아티스트, 표시 이름). 같은 앨범의 크레딧 표기·대소문자 차이를 합침. 아티스트 병합 규칙 반영 | 앨범 2,197개 (5회 이상 1,061개) |
| 이름 표기 | 위 결과 = 병합 규칙(`artist_merge.txt`, `title_merge.txt`)이 적용된 기록의 표기 = MusicBrainz 기준 정리된 이름 | 따로 계산할 것 없음 |
| 재생 수·기간 | `get_filtered_df(start,end)` (시간대는 `timeutil`) + `resolve_all` 로 묶어 셈 | 프런트 `PeriodBar` 의 `start/end` 를 그대로 넘긴다 |
| 처음 들은 날(동점 처리) | 행의 `utc_time` → `timeutil.to_local` | 이미 `library.py` 가 같은 방식으로 씀 |
| 커버 | `lastfm/album_art.get_album_art(artist, album)` → 캐시 → Last.fm(Pro 필요) → Cover Art Archive. 직접 지정은 `cover_overrides` 가 우선. 프런트는 `/api/album-art` | 상위 100개 중 97개 캐시 있음 / 3개 "없음". **새 외부 호출 방지**: 후보 API 는 캐시만 읽어 `cover_url` 을 준다 (조회는 칸을 눌러 열 때 기존 `/api/album-art` 가 한다) |
| 발매 연도 | `album_years.AlbumYearLookup.get(artist, album)` (수동 보정 > MusicBrainz > Apple). `analysis/decades.py` `build_decades` 가 같은 방식으로 연대 집계 | 앨범 1,892/2,197 (86%) 에 연도 있음. 연대 탑스터는 이 비율(재생 수 기준)을 같이 보여 줌 (`RELIABLE_COVERAGE=0.7` 재사용) |
| 장르 | `lastfm/client._cache_path` 태그 캐시 (읽기 전용, `detail_extra._read_tags`) — **아티스트 단위**, 0~100 점수 | 앨범 단위 불가 (위 0절 ②). 앨범별 장르가 필요하면 ListenBrainz release-group 태그를 새로 받아 캐시해야 하고 이는 새 외부 호출이라 **먼저 묻는다** |
| 좋아요 | `favorites.list_favorites(path, df)` → 곡마다 `album`(그 곡을 가장 많이 들은 앨범) | 곡 단위 |
| 검색 | `analysis/search.search_library` → `albums:[{name, artist, count}]` (`/api/search`) | 커스텀 편집의 "칸에 넣기"가 재사용 (기간 없이 전체 기록으로) |
| 저장 규약 | `favorites.py` 의 `load/save`(임시 파일 → `os.replace` 원자적 쓰기), 위치 `DATA_DIR` | `rules.path()` 는 `data/rules/*.txt` 규칙 파일용이라, JSON 사용자 데이터는 `favorites.json`·`cover_overrides.json` 처럼 `data/` 바로 아래가 맞다 → **`data/topsters.json`** (gitignore 대상인 `data/` 안) |

## 2. 프리셋 = "후보 목록을 돌려주는 함수"

```python
# backend/app/analysis/topster.py
PRESETS: dict[str, Preset]          # id -> 함수 (df, params) -> list[Candidate]
```

`Candidate` = `{key, artist, album, count, first_played, year, cover_url(캐시만)}`. 정렬·중복 제거·표기는 모두 공용 함수 한 곳(`_rank_albums`)에서 한다. 프리셋을 늘리려면 함수 하나와 `PRESETS` 한 줄만 더하면 된다.

| id | 화면 이름 | 인자 | 후보 규칙 | 같이 보여 줄 신뢰 비율 |
|---|---|---|---|---|
| `top` | 톱 앨범 | `start`,`end` (없으면 전체) | 기간 안 재생 수 순 | — |
| ~~`loved`~~ | ~~개인 최애~~ | | **뺀다 (결정 ③)**. ♥ 는 곡 단위라 연동하지 않는다. "내 최애"는 저장한 커스텀 탑스터가 맡는다 | |
| `genre` | 장르별 | `genre`, `start`,`end` | **앨범 태그**(12절)에 그 장르가 상위 `TOP_TAGS` 개 안에 있는 앨범, 재생 수 순. 앨범 태그가 없는 앨범은 **아티스트 태그로 대신하되 "아티스트 기준" 표시** | **장르를 아는 재생 비율**(앨범 기준 / 아티스트 기준 따로) |
| `decade` | 연대별 | `decade`(1990 등), `start`,`end` | 발매 연도(수동 보정 포함)가 그 연대인 앨범, 재생 수 순 | **연도를 아는 재생 비율** |
| `artist` | 아티스트별 | `artist`, `start`,`end` | 그 아티스트(병합 묶음 포함) 앨범, 재생 수 순 | — |

- "올해 / 작년 / 연도 선택 / 날짜 직접 / 전역 기간 따라가기"는 **`top` 의 `start,end` 를 채우는 프런트 편의**다 (연·날짜 계산은 `tz.ts`, 서버는 `timeutil`). 서버에 시간대 코드가 새로 생기지 않는다.
- 동점 순서(결정적): 재생 수 ↓ → 처음 들은 날 ↑ → `name_key(앨범)` → `name_key(아티스트)`.
- 후보가 모자라면 **빈 칸**으로 둔다 (추측으로 채우지 않음). `candidates` 응답에 `available` 개수를 넣어 화면이 "후보 N개뿐"이라고 알린다.
- 상수(설정으로 드러냄): `DEFAULT_COLS=5`, `DEFAULT_ROWS=5`, `MIN_PLAYS=1`, `TOP_TAGS=3`, `MIN_TAG_SCORE=30`, `MAX_COLS=MAX_ROWS=10`, `MAX_SAVED=100`.

## 3. 표시 옵션

| 옵션 | 값 | 기본 |
|---|---|---|
| 칸 수 | 열 1~10 × 행 1~10, 버튼 3·4·5·6·7·10(정사각) + 직접 입력 | 5×5 (`DEFAULT_*`) |
| 이름 표시 | 켜기/끄기 (위치 옵션 없음) | **끔** → 커버 격자만(정사각 칸) |
| ↳ 아티스트 / 앨범 / 순위 번호 | 아티스트·앨범 둘 다 끄면 이름 표시를 끈 것과 같다. 앨범만 켜면 앨범 이름만 | 아티스트+앨범, 번호 끔 |
| 배경 | 검정 / 흰색 | 검정 |
| 칸 간격 | 버튼 없음 / 좁게 / 보통 (칸 크기의 0 / 1.3 / 2.6 %) + 0~10 % 슬라이더로 직접 (저장값은 숫자 %, 옛 "none/tight/normal" 은 읽을 때 변환) | 1.3 % |
| 이름 글자 크기 | 자동 크기의 50~150 % 슬라이더 (줄 높이의 95 % 를 넘지 않게 제한해 줄이 겹치지 않는다) | 100 % (자동) |
| 정렬 (프리셋 공통) | 재생 수 / **오래 들은 순**(청취 시간 = 재생마다 곡 길이 합, 앱의 "시간" 순위와 같은 정의) | 재생 수 |
| 칸 크기(출력) | 200 / 300 / 400 px | 300 |
| 제목 문구, 이름·기간·로고 표시 | 접힌 "고급" 안. 켜면 격자 위/아래 한 줄 | 모두 끔 (참고 이미지처럼 아무것도 안 붙음) |

### 3-1. 이미지 계산 (미리보기·저장이 같은 함수)

```
gap      = round(cell × 간격비율)
격자 폭  = cols×cell + (cols+1)×gap          격자 높이 = rows×cell + (rows+1)×gap
행 r 의 윗선 y_r = gap + r×(cell+gap)
이름 열  : x = 격자 폭 + gap, 폭 = min(가장 긴 줄의 측정 폭, LIST_MAX_EM × 글자 크기) + gap
줄 높이  lineH = cell / cols                  (모든 행 같은 값)
글자 크기 font = min(lineH × 0.75, cell × 0.11)   → 블록 높이 = n×lineH ≤ cell  (행 높이를 못 넘음)
행 r 의 이름 블록: 맨 윗줄을 y_r 에 맞추고 n_r 줄 (n_r = 그 행의 칸 수, 마지막 행은 모자랄 수 있음)
줄 하나 = "[순위. ]아티스트 - 앨범", 흰색(흰 배경이면 검정), 고정폭 폰트 스택, 폭을 넘으면 … 로 자름 (줄바꿈 없음)
```

- 폰트 스택: `ui-monospace, "SF Mono", Menlo, "Apple SD Gothic Neo", monospace` (한/일은 시스템 폰트로 넘어가고, 폭은 `measureText` 로 재서 맞춘다).
- 커버 없음 → 회색 칸 + 이름 줄은 그대로. **후보 부족(빈 슬롯)** → 칸 없음(배경색 그대로) + 이름 줄은 빈 줄. 빈 칸과 회색 칸이 구별된다.
- 코너는 둥글게 하지 않는다 (`Share.tsx` `drawCover` 는 모서리를 깎으므로 새 함수를 쓴다).
- 미리보기: 같은 `draw()` 를 화면 폭에 맞춘 스케일로 그린다. 저장은 `scale=1`, 단 캔버스 면적이 `MAX_CANVAS_PIXELS`(터치 기기 16M, 그 밖 64M)를 넘으면 칸 크기를 낮춰 그리고 "폰에서는 N px 로 저장돼요" 를 한 줄 알린다.

**이름 열은 자르지 않는다 (2026-12-06 사용자 결정, 앞의 "말줄임" 규칙을 대체).** 열 폭 = 가장 긴 줄의 폭이라 이름이 길면 이미지가 옆으로 넓어진다. 캔버스 면적 한도를 넘으면 `fitCell` 이 칸 크기를 줄인다 (폰은 약 1,600만 픽셀). 제목 줄(헤더)만 폭 안에서 말줄임한다.

### 3-2. 파일 구성 (단계 C)

- `frontend/src/topsterCanvas.ts` — 순수 그리기: `layout(opts)`(치수 계산), `drawCoverGrid(ctx, layout, covers)`, `drawNameBlocks(ctx, layout, lines)` **(두 함수는 따로)**. DOM·상태 없음 → Node 로 레이아웃 계산을 직접 검증 가능.
- `frontend/src/Topster.tsx` — 화면(미리보기, 옵션, 편집, 저장 목록, 내보내기).
- `Share.tsx` 에서 가져다 쓰는 것: `cover()`, `imageSrc`, `logoReady`, `drawBrand`, `fitFont` (이미 `export` 된 것은 그대로, `fitFont`·`setFont` 만 `export` 추가).

## 4. 커스텀 편집

- 편집 중인 탑스터는 `TopsterProvider` 하나가 들고 있다 (`Selection.tsx` 의 `useSelection` 방식을 따름). 그래서 상세 서랍·순위 행 어디서나 "탑스터에 추가"가 같은 곳에 담긴다.
- 칸 동작: 칸을 누르면 작은 행동 줄 — `◀ ▶`(순서 이동) · 바꾸기(검색) · 커버 지정(기존 `CoverEditor`) · 상세 열기(`useDetail`) · 비우기. 데스크톱은 끌어서 놓기도 가능, 폰은 **칸 선택 → 다른 칸 선택으로 맞바꾸기 + ◀ ▶** (HTML5 끌어놓기는 터치에서 안 되어서).
- 검색 결과에 **내가 안 들은 앨범은 나오지 않는다** (`/api/search` 가 기록에서만 찾음). 검색창 아래에 "들은 앨범만 넣을 수 있어요" 한 줄.
- "프리셋에서 시작 → 수정": 손댄 칸은 `pinned: true`. 같은 프리셋을 다시 적용할 때 고정 칸이 있으면 "고정한 N칸은 그대로 둘까요?"(예 = 고정 칸 유지, 나머지만 새로 채움 / 아니오 = 모두 새로).
- 저장 이름·저장·불러오기·복제·삭제(확인 창)·이름 바꾸기. 삭제·덮어쓰기는 확인.

## 5. 저장 형식 `data/topsters.json`

```json
{
  "version": 1,
  "items": [
    {
      "id": "t-20261206-a1b2",
      "name": "내 최애 6×6",
      "created": "2026-12-06",
      "updated": "2026-12-06",
      "cols": 6, "rows": 6,
      "options": {"names": true, "artist": true, "album": true, "rank": false,
                  "bg": "black", "gap": "tight", "cell": 300,
                  "title": "", "show_title": false, "show_user": false, "show_period": false, "show_logo": false},
      "preset": {"id": "top", "params": {"start": "2026-01-01", "end": "2026-12-31"}},
      "slots": [
        {"artist": "…", "album": "…", "pinned": true},
        null
      ]
    }
  ]
}
```

- `slots` 는 **결과 스냅샷**이다 (프리셋을 다시 계산한 값이 아님). 순서 = 칸 순서(왼쪽 위 = 1), `null` = 빈 칸.
- 슬롯의 연결 키는 `(name_key(아티스트), name_key(앨범))` 이고, 읽을 때 `library.select_rows`(아티스트 병합 규칙 `merged_targets` 와 대소문자·띄어쓰기 무시) → 못 찾으면 `title_merge` 규칙의 `variant → canonical` 로 새 앨범 이름을 한 번 더 찾는다. 그래도 없으면 `found:false` → 화면에 "이 칸은 앨범을 찾지 못했어요" + 회색 칸 (저장된 이름은 그대로 보존).
- 원자적 쓰기(임시 파일 → `os.replace`, `favorites.save` 방식). CSV 는 읽기만 하고 `data_lock` 도 필요 없다. 깨진 파일은 빈 목록으로 읽는다 (앞서 파일을 덮어쓰지 않는다: 읽기 실패 시 저장 전에 `.bak` 한 부 남김).

## 6. API (단계 B)

| 메서드·경로 | 용도 |
|---|---|
| `GET /api/topster/presets` | 프리셋 목록 + 연대·장르 선택지(재생 수 순) + 신뢰 비율 |
| `GET /api/topster/candidates?preset=&start=&end=&genre=&decade=&artist=&limit=&metric=` | 후보 (기본 `preset=top`, 빈 기록이어도 `items:[]`). `metric=time` 이면 청취 시간 순(항목에 `seconds`, 응답에 `time_coverage`) |
| `POST /api/topster/resolve` | 슬롯 목록 → 현재 기준 이름·재생 수·`cover_url`(캐시)·`found` |
| `GET /api/topster/saved` | 저장 목록 (`data/topsters.json`) |
| `POST /api/topster/saved` | 만들기·덮어쓰기(`id` 있으면 교체). 복제는 새 `id` 로 보냄 |
| `DELETE /api/topster/saved?id=` | 삭제 (화면이 확인 창을 거친다) |
| `GET/POST /api/album-mbid` | 앨범에 MusicBrainz release-group ID 를 직접 지정·해제 (15절). 탑스터 전용은 아니지만 커버·연도가 틀릴 때 쓴다 |

GET 은 `tests/test_endpoint_smoke.py` 가 자동으로 부르므로 빈 데이터·Apple 만 있는 데이터에서도 `items:[]` 로 오류 없이 답한다. POST·DELETE 는 기존 보안 미들웨어(CSRF·Host 검사)를 그대로 거친다.

## 7. 화면 구성안 (모두 같은 이미지 규칙) — **결정: 안 1 (11절 ①)**

**안 1 — 미리보기 + 오른쪽 설정 패널 (선택됨)**

```
┌───────────────────────────────────┬───────────────────────┐
│                                   │ 프리셋  [톱 앨범 ▾]     │
│       미리보기 (저장할 그림과 같음)    │  올해 · 작년 · 연도 ▾   │
│       ┌──┬──┬──┐  A - 앨범1       │ 칸 수   3 4 5 6 7 10   │
│       │  │  │  │  B - 앨범2       │         [ 6 ]×[ 6 ]    │
│       ├──┼──┼──┤  C - 앨범3       │ 이름    ● 켬  □ 아티스트 │
│       │  │  │  │  …              │         □ 앨범 □ 번호   │
│       └──┴──┴──┘                  │ ▸ 고급 (배경·간격·크기)   │
│                                   │ [PNG 저장] [복사]       │
│   칸을 누르면 행동 줄               │ ── 저장한 탑스터 ──      │
│                                   │ 내 최애 · 2026 · …      │
└───────────────────────────────────┴───────────────────────┘
폰: 미리보기가 위, 설정 패널이 아래로 쌓임 (미리보기는 축소 표시)
```
- 설정 순서가 요청과 같다 (프리셋 → 칸 수 → 이름). 칸이 사라지는 빈 공간이 없다.

**안 2 — 단계형 (1 프리셋 → 2 칸 수·이름 → 3 편집·저장)**: 한 번에 한 가지만 보여 폰에 좋지만, 옵션을 바꿀 때마다 앞뒤로 오가야 하고 미리보기가 작아진다.

**안 3 — 가로 칩 한 줄 + 전체 폭 미리보기**: 프리셋·칸 수·이름 토글을 위쪽 칩 한 줄로 두고 미리보기를 가로 전체에. 가장 단출하지만 넓은 화면에서 정사각 미리보기 양옆이 비어 어정쩡하고, 저장 목록·고급 옵션 둘 곳이 마땅치 않다.

## 8. 화면 위치 — **결정: B (별도 탭, 11절 ②)**

| 안 | 내용 | 장단 |
|---|---|---|
| A | **음악 구역 안의 "탑스터" 섹션** (`Library` 아래). 전역 `PeriodBar`·앨범 순위와 같은 구역 | 탭 수 그대로(7개). 순위를 보다가 바로 만든다. 섹션이 길어짐 |
| B | 별도 탭 "탑스터" (8번째) | 편집 공간이 넉넉. 레이아웃 정리 방향(합치기)과 반대, 탭 수 증가 |
| C | 공유 이미지 대화상자(`ShareDialog`)에 카드 종류로 추가 | 이미지 흐름과 같은 곳. 하지만 그 대화상자는 "기간 → 한 장" 구조라 칸 편집·저장 목록이 들어갈 자리가 없음 |

연결 진입점 (위치와 상관없이): 앨범 상세 서랍·순위 행·검색 결과의 "탑스터에 추가", 칸 → 상세 서랍(`useDetail`), 커버 없는 칸 → `CoverEditor`.
**제안만 하고 만들지 않는 것**: Replay 마지막 장·`ShareButton`(연말 요약)에 "올해의 앨범 탑스터 만들기" — `top` 프리셋을 올해(`start/end`)로 열고 해당 섹션으로 스크롤. 고르면 만든다.

## 9. 테스트 계획 (단계 B, 합성 데이터만·네트워크 없음)

- 정렬 결정성(같은 재생 수에서 처음 들은 날 → 이름), 입력 행 순서를 섞어도 같은 결과
- 중복 제거(크레딧 표기·대소문자만 다른 앨범은 한 칸), 병합 규칙 뒤 이름
- 빈 데이터·후보 부족(`available < 칸 수`) → 빈 칸
- 프리셋별: 기간 경계(시간대), 연대(연도 모름 제외·신뢰 비율), 장르(가짜 앨범·아티스트 태그, 앨범 태그 우선·아티스트 태그 대체·반영 비율), 아티스트 병합 묶음
- 앨범 태그 채우기(12절): 가짜 `request` 로 배치 분할·캐시 쓰기·이미 있는 값 유지·오류 시 캐시 안 함
- 저장: 원자적 쓰기, 깨진 파일, 키가 이름 병합(아티스트·앨범 제목) 뒤에도 이어지는지, 못 찾으면 `found:false`
- `test_endpoint_smoke.py` 통과, `socket.socket.connect` 를 막고 전체 실행 시 연결 0건

## 10. 프런트 눈으로 확인할 것 (단계 D)

1×1, 10×10, 1×N / 커버 없는 앨범 / 아주 긴 이름의 말줄임 / 한·일·영 혼합 / 이름 표시 끔·아티스트만·앨범만 / **이름 줄 수 = 그 행의 칸 수** / 앨범 5개뿐인 사용자 / 폰 폭 / 저장한 PNG 파일 자체 (크기·검은 배경·글자 경계)

## 11. 결정 기록 (2026-12-06, 사용자 답변)

| # | 질문 | 결정 | 계획에 미치는 영향 |
|---|---|---|---|
| ① | 화면 구성 | **안 1: 미리보기 + 오른쪽 설정 패널** | 7절 그대로. 폰에서는 위아래로 쌓음 |
| ② | 화면 위치 | **별도 탭 (8번째, "탑스터")** | `App.tsx` `TABS` 에 `topster` 추가(`TabId`·스크롤 감시·내비 포함). 편집 공간이 넓다. 탭 수는 늘지만 사용자가 택함. 상세 서랍 등의 "탑스터에 추가"는 이 탭으로 이동·스크롤 |
| ③ | 개인 최애 | **프리셋을 뺀다** (♥ 연동 없음) | `loved` 프리셋·`fill` 인자 삭제. "내 최애"는 저장한 커스텀 탑스터. 새 좋아요 기능도 만들지 않음 |
| ④ | 장르 | **앨범 태그를 새로 받아 캐시한다** | 새 외부 호출 → 12절의 세부를 구현 전에 한 번 더 확인 |

## 12. 앨범 태그 받기 (새 외부 호출 — 구현 전 확인 대기)

CLAUDE.md "외부 서비스"와 이 기능 요청 3절("새 외부 호출은 먼저 묻는다")에 따라 **구현에 들어가기 전에** 아래 설계를 승인받는다.

- **어디서**: ListenBrainz 메타데이터 `GET /1/metadata/release_group/` 에 `inc=tag` 를 붙인 배치 요청. 이미 `listenbrainz_meta.fill_covers` 가 같은 엔드포인트를 같은 배치 크기(40개)로 부르고 있고, 앨범→release group MBID 는 `collect()` 가 이미 모은다 (이름이 맞는지 `fill_covers` 와 같은 규칙으로 확인: 정규화해서 같을 때만). MusicBrainz 이름 검색은 쓰지 않는다 (초당 1회라 느림).
- **제약 준수**: `scripts/fetch_listenbrainz.request_json` 재사용 (User-Agent, `X-RateLimit-*` 헤더 준수). 실패·일시 오류는 캐시하지 않는다. 테스트는 가짜 `request` 로만.
- **어디에 저장**: 새 캐시 `backend/cache/album_tags.json` (기존 `_slugify`·`durations.cache_key`·`_cache_path` 키 규칙은 건드리지 않고, 키는 `album_years.cache_key(artist, album)` 와 같은 정규화). `{key: {"tags":[{name,count}], "src":"listenbrainz", "fetched_at"}}`. 태그가 없다고 확인된 것도 기록하되 `RETRY_UNKNOWN_DAYS` 뒤 다시 시도.
- **언제**: 새로고침 뒤 부가 정보 묶음(`scripts/fill_from_listenbrainz.py`)의 단계에 `album_tags` 를 하나 더한다 — 기존 `covers`·`tags` 단계와 같은 방식, 이미 아는 값은 건드리지 않음. 처음 한 번은 앨범 2,197개 ÷ 40 ≈ **55번 요청**, 이후엔 새 앨범만.
- **태그 해석**: MusicBrainz 장르(`genre_mbid` 있는 태그)가 있으면 그것만, 없으면 일반 태그 (`listenbrainz_meta.artist_tags` 와 같은 규칙). 상위 `TOP_TAGS=3`.
- **대체 경로**: 앨범 태그가 없는 앨범은 아티스트 태그(`detail_extra._read_tags`)를 쓰고 후보 항목에 `genre_src: "artist"` 로 표시 → 화면에 "아티스트 기준" 배지.
- **확인함 (2026-12-06, 승인 후 공개 메타데이터 1건)**: `inc=tag` 응답에 `tag.release_group`(앨범 태그, `genre_mbid` 포함)과 `tag.artist` 가 따로 온다. 그래서 앨범 태그는 `tag.release_group` 만 쓰고 아티스트 태그는 쓰지 않는다. 요청 한도 헤더(`X-RateLimit-*`, 30회/창)가 오며 `request_json` 이 이미 지킨다.
- **아직 안 한 것**: 실제 내 기록으로 `fill_from_listenbrainz.py --full` 을 돌려 캐시를 채우는 일 (토큰을 쓰는 약 100번 요청이라 사용자가 직접 돌린다). 채우기 전에는 장르 후보가 전부 "아티스트 기준"으로 나온다.

## 13. 단계 B 현황 (백엔드, 2026-12-06 끝남)

12절 승인 후 → ① `analysis/topster.py`(후보·정렬·프리셋) + `topster_store`(저장) + 엔드포인트 + 테스트 → ② 앨범 태그 채우기(`listenbrainz_meta.fill_album_tags`, 새 캐시) + 테스트. 각 끝에 `unittest`·`tsc` 를 돌리고 멈춘다.

**만든 것**: `backend/app/analysis/topster.py`(후보·프리셋·저장 칸 다시 찾기), `topster_store.py`(`data/topsters.json`), `backend/app/album_tags.py`(앨범 태그 캐시), `listenbrainz_meta.fill_album_tags` + `fill_from_listenbrainz.py` 단계, 엔드포인트 6개(`main.py`), 테스트 `tests/test_topster.py`·`test_album_tags.py` (+ 기존 `test_listenbrainz_meta.py` 가 진짜 캐시를 건드리지 않게 격리).
**확인**: 전체 820개 통과, `socket.connect` 를 막은 실행에서 연결 시도 0건, `tsc` 통과. 실제 기록(앨범 2,197개)에서 후보 계산 0.2초·프리셋 선택지 0.5초·저장 칸 100개 다시 찾기 1.1초, 행 순서를 섞어도 같은 결과.

## 14. 단계 C 현황 (프런트, 2026-12-06 끝남)

**만든 것**: `frontend/src/topsterCanvas.ts`(순수 치수·그리기), `Topster.tsx`(`TopsterProvider`·`TopsterTab`·`TopsterAddButton`), 8번째 탭(`App.tsx`, 번호 07 / 데이터는 08), 앨범 상세의 "＋ 탑스터에 추가", `index.css` 의 `.tp-*`. `Share.tsx` 는 `loadImage`·`fetchUsername` 에 `export` 만 추가.
- 편집 중인 탑스터 하나를 앱 전체가 공유하고 브라우저에 초안으로 기억한다 (`aym.topster.draft`). 칸은 이름만 저장하고 열 때마다 `resolve` 로 다시 찾는다. 손댄 칸은 "고정"이라 프리셋을 다시 채울 때 유지할지 묻는다.
- 커버는 받는 대로 칸에 채운다 (처음 보는 커버는 이미지 프록시가 외부에서 받아 와서 장당 수 초 걸린다 — 10×10 첫 로딩은 1분쯤). 못 받은 칸은 "커버를 받지 못한 칸"으로 센다.
- 기간 선택(연도·직접 날짜)은 기록이 있는 달(`/api/ai-prompt/periods`) 범위로 제한한다. 연대 칩은 원래 기록의 앨범 발매 연도에서 만든다.

**눈으로 확인함 (실제 기록, Browser 패널)**: 5×5·4×3·9×3·1×1·10×10, 이름 켬(행마다 블록, 줄 수 = 그 행 칸 수, 끝까지 표시), 장르 프리셋(상태줄에 아는 비율·"아티스트 태그 기준" 칸 수), 오래 들은 순(`/api/library/list?metric=time` 앨범 상위와 일치), 칸 맞바꾸기·비우기·고정 칸 유지 채우기, 저장→불러오기→삭제, 375px 폭(가로 넘침 없음, 독 8칸 가로 스크롤), 저장한 PNG 자체(5×5+이름 2504×1524, 9×3+이름 4506×948 — 긴 이름이 잘리지 않음).
**확인 못 함**: 실제 iPhone Safari(캔버스 한도 자동 축소 경로 포함), "복사"(클립보드), "커버 지정" 창, "직접" 날짜 기간, 끌어서 놓기(합성 클릭으로만 시험), 커버 없는 앨범·앨범 5개뿐인 사용자는 테스트 데이터로만.

## 15. 추가 요청 (2026-12-06)

1. **오래 들은 순** — 위 3절·6절. 테스트 `TimeMetricTest`.
2. **MusicBrainz 앨범 직접 지정** — 원인: MusicBrainz 이름 검색이 제목이 같은 앨범(예: 비틀즈 "The Beatles" 142개, 점수 전부 100)에서 상위 10개만 보고 첫 이미지를 골라 1968 화이트 앨범(14번째)이 아닌 1990 컴필레이션 커버·1967 연도가 잡혔다. 영향은 **커버와 발매 연도**뿐이다 (재생 수·이름·앨범 장르 태그는 이름 검색을 안 쓴다).
   - 사용자가 앨범 상세 "고급"에 MusicBrainz 앨범 주소나 ID 를 적으면 `data/rules/album_mbid.txt`(`아티스트 :: 앨범 -> ID`)에 저장하고, 그 앨범은 이름 검색을 건너뛴다. 커버 = Cover Art Archive 의 그 ID 앞면, 연도 = 그 ID 의 최초 발매일 (`album_years.json` 에 `src="musicbrainz:id"`; 수동 연도 보정이 있으면 그것이 우선). 해제하면 이 ID 로 채운 캐시만 지운다.
   - 적용 때만 MusicBrainz 조회 1건 + CAA HEAD 1건 (사용자가 버튼을 눌렀을 때). `backend/app/album_mbid.py`, `musicbrainz.release_group_info/cover_url_for_id`, `album_art._pinned_cover`, `MbidFix.tsx`, 테스트 `tests/test_album_mbid.py`.
   - 사용자가 비틀즈에 적용해서 연도 1968·커버 화이트 앨범으로 바뀐 것을 파일로 확인함.
3. **고급: 글자 크기·칸 간격 직접 설정**, **이름 열 안 끊김**, **연도 선택지 기록 범위** — 3절·14절.

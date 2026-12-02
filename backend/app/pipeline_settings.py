"""
정리 파이프라인(전처리·이중 기록 정리·Apple 세션 등)의 기준값. 코드에 박혀 있던 숫자를 한곳에 드러낸 것이다.

  - 기본값은 아래 SPEC (지금까지 코드에 있던 값 그대로라 결과가 바뀌지 않는다).
  - 바꾸려면 data/rules/pipeline.txt 에 `키 = 값` 을 적는다 (# 은 주석). 적지 않은 키는 기본값이다.
    각 키의 뜻은 config/defaults/pipeline.txt (배포용 설명)에 있다.
  - 모르는 키, 숫자가 아닌 값, 범위를 벗어난 값은 무시하고 기본값을 쓴다 (경고만 stderr 에 남긴다).
  - 값은 프로세스가 시작할 때 한 번 읽는다. 바꾸면 서버를 다시 켜거나 스크립트를 다시 돌린다.
  - 백업 보관(BACKUP_KEEP, BACKUP_KEEP_DAYS)은 환경 변수/.env 로 정한다 (scripts/csv_backup.py).

표준 라이브러리만 쓴다 (scripts/ 에서도 가볍게 가져다 쓰도록).
"""

import sys
from pathlib import Path

from app import rules

FILE_NAME = "pipeline.txt"

# 키: (기본값, 최소, 최대). 기본값이 정수면 정수로, 실수면 실수로 읽는다.
SPEC: dict[str, tuple] = {
    # 가짜(반복 스캔) 스크로블 판정 — scripts/preprocess.py, scripts/detect_fake_scrobbles.py
    "context_seconds": (7200, 0, 86400),               # 반복/충돌 판정에 쓰는 앞쪽 문맥 범위(초)
    "clash_tolerance": (3, 0, 60),                     # 다른 곡이 같은 초로 보는 허용 오차(초)
    "max_loop_gap_seconds": (3600, 1, 86400),          # 이보다 긴 간격은 "반복 재생"으로 보지 않는다(초)
    "duration_tolerance_seconds": (2, 0, 30),          # 반복 간격과 곡 길이를 비교할 때 허용 오차(초)
    "log_rules": (1, 0, 1),                            # 1 이면 Apple 재생 로그로 가짜를 판정한다 (0 이면 로그 규칙을 끈다: 완전 중복·충돌 규칙만)
    # A/L 이중 기록 정리 — scripts/dedupe_al_doubles.py
    "al_hold_window": (1800, 1, 86400),                # L 시각 앞뒤 이 초 안에 Apple 재생이 없으면 보류
    "al_edge": (5, 0, 60),                             # "다른 곡 재생 중" 판정에서 세션 시작·끝 여유(초)
    "al_claim": (60, 0, 3600),                         # A 행이 이 초 안의 Apple 세션을 기록한 것으로 본다
    # Apple 재생 세션 만들기 — scripts/build_apple_sessions.py (fill_apple_gaps 도 이 세션을 쓴다)
    "apple_session_pos_tol_ms": (3000, 0, 60000),      # 재생 위치 연속성 허용 오차(ms)
    "apple_session_time_gap_sec": (1800, 0, 86400),    # 한 세션으로 묶을 최대 시간 간격(초)
    # 로컬 파일 재생 추정 — scripts/fill_local_plays.py
    "local_play_gap_s": (30, 0, 600),                  # 추정 재생 사이의 여유(곡 길이에 더한다, 초)
    "local_play_default_duration_s": (240, 1, 3600),   # 곡 길이를 모를 때(초)
    # Apple 쌍둥이 정리 — scripts/dedupe_apple_twins.py (--max-gap 으로도 줄 수 있다)
    "apple_twins_max_gap": (120, 1, 3600),             # 같은 재생으로 볼 최대 시간 차이(초)
}
DEFAULTS = {k: v[0] for k, v in SPEC.items()}

_cache: dict = {"values": None, "problems": []}


def path() -> Path:
    return rules.path(FILE_NAME)


def parse(text: str) -> tuple[dict, list[str]]:
    """`키 = 값` 줄을 읽어 (설정값, 문제 목록)을 돌려준다. 문제가 있는 줄은 건너뛴다."""
    values, problems = dict(DEFAULTS), []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" not in line:
            problems.append(f"{n}번째 줄: `키 = 값` 형식이 아니에요")
            continue
        key, value = (x.strip() for x in line.split("=", 1))
        if key not in SPEC:
            problems.append(f"{n}번째 줄: 모르는 키 '{key}'")
            continue
        default, low, high = SPEC[key]
        try:
            number = float(value)
        except ValueError:
            problems.append(f"{n}번째 줄: '{key}' 의 값 '{value}' 은 숫자가 아니에요")
            continue
        if isinstance(default, int):
            if number != int(number):
                problems.append(f"{n}번째 줄: '{key}' 는 정수여야 해요 ('{value}')")
                continue
            number = int(number)
        if not (low <= number <= high):
            problems.append(f"{n}번째 줄: '{key}' 는 {low} ~ {high} 사이여야 해요 ('{value}')")
            continue
        values[key] = number
    return values, problems


def load(file: Path | None = None) -> dict:
    """사용자 규칙 파일(data/rules/pipeline.txt)의 값을 기본값 위에 덮어쓴 설정. 파일이 없으면 기본값."""
    target = Path(file) if file else path()
    try:
        text = target.read_text(encoding="utf-8-sig")
    except OSError:
        return dict(DEFAULTS)
    values, problems = parse(text)
    for p in problems:
        print(f"[pipeline.txt] {p} — 무시하고 기본값을 씁니다", file=sys.stderr)
    return values


def get(name: str):
    """설정값 하나. 프로세스에서 처음 부를 때 파일을 읽고 기억한다."""
    if _cache["values"] is None:
        _cache["values"] = load()
    return _cache["values"][name]


def reset() -> None:
    """기억한 값을 잊는다 (테스트용)."""
    _cache["values"] = None

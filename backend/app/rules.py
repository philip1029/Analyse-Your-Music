"""
사용자의 규칙 파일(아티스트 병합·제목 병합·앨범 연도·별칭 등)이 놓이는 곳 하나.

  - 사용자 규칙: data/rules/<이름>.txt  (gitignore 대상. 앱이 병합·연도 편집 때 직접 쓰는 곳도 여기다)
  - 형식 설명·기본값: config/defaults/<이름>.txt  (git 에 올라가는 배포용. 규칙 없이 주석(형식 설명)만 있거나 범용 기본값)
  - 규칙 파일이 아직 없으면 migrate() 가 한 번 만든다: 옛 위치 config/<이름>.txt 가 있으면 그 내용을 옮기고(예전 버전에서 업데이트한 경우),
    없으면 config/defaults 의 파일을 복사한다 (그러면 사용자가 열었을 때 형식 설명이 보인다).
  - 읽는 쪽은 rules.path("이름.txt") 만 쓴다. 환경 변수 AYM_RULES_DIR 로 폴더를 바꿀 수 있다 (테스트·여러 프로필용).
  - 생성물(normalize_artists.py 가 만드는 artist_canonical.txt)은 규칙이 아니라 data/ 에 둔다 (migrate_generated()).

path() 는 파일을 만들지 않는다 (모듈을 가져오기만 해도 디스크를 건드리지 않게). 만드는 일은 migrate() 가 서버 시작과 정리 스크립트 시작 때 한다.
표준 라이브러리만 쓴다.
"""

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LEGACY_DIR = ROOT / "config"
DEFAULTS_DIR = ROOT / "config" / "defaults"
DATA_DIR = ROOT / "data"

# 사용자 규칙 파일 (data/rules/ 로 옮기거나 기본값을 복사하는 대상)
RULE_FILES = [
    "album_mbid.txt",
    "album_years.txt",
    "artist_aliases.txt",
    "artist_keep_separate.txt",
    "artist_merge.txt",
    "artist_photo_names.txt",
    "title_merge.txt",
    "fun_words.txt",
    "recommend.txt",
    "pipeline.txt",
]
GENERATED_FILES = ["artist_canonical.txt"]          # 규칙이 아니라 스크립트가 만드는 결과: data/ 에 둔다


def rules_dir() -> Path:
    override = (os.environ.get("AYM_RULES_DIR") or "").strip()
    return Path(override).expanduser() if override else DATA_DIR / "rules"


def path(name: str) -> Path:
    """사용자 규칙 파일의 경로 (만들지 않는다)."""
    return rules_dir() / name


def default_path(name: str) -> Path:
    return DEFAULTS_DIR / name


def migrate() -> list[str]:
    """없는 규칙 파일을 만든다. 만든 파일 이름 목록을 돌려준다 (이미 있는 파일은 절대 덮어쓰지 않는다)."""
    created = []
    target = rules_dir()
    for name in RULE_FILES:
        dst = target / name
        if dst.exists():
            continue
        for src in (LEGACY_DIR / name, DEFAULTS_DIR / name):
            if src.is_file():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                created.append(name)
                break
    return created


def migrate_generated(data_dir=None) -> list[str]:
    """옛 위치(config/)에 있던 생성물을 data/ 로 옮긴다 (이미 있으면 그대로 둔다)."""
    created = []
    target = Path(data_dir) if data_dir else DATA_DIR
    for name in GENERATED_FILES:
        dst, src = target / name, LEGACY_DIR / name
        if not dst.exists() and src.is_file():
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            created.append(name)
    return created

"""
스크로블 CSV 를 찾는 단 하나의 규칙. 서버와 모든 정리 스크립트가 이 함수를 쓴다
(예전에는 서버는 정렬하지 않은 glob 의 첫 파일, 스크립트는 정렬한 첫 파일을 써서 파일이 둘이면 서로 다른 파일을 볼 수 있었다).

  1. .env(또는 환경 변수)의 DATA_CSV 가 있으면 그 파일 (data 폴더 기준 상대 경로 또는 절대 경로)
  2. 없으면 data/*_scrobbles.csv 가 하나일 때 그 파일
  3. 여러 개면 어느 것을 쓸지 모르므로 DataFileError (조용히 하나를 고르지 않는다)
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATA_DIR = ROOT / "data"


class DataFileError(Exception):
    pass


def _setting(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value
    env = ROOT / ".env"
    if env.exists():
        try:
            from dotenv import dotenv_values
            return dotenv_values(env).get(name)
        except Exception:
            return None
    return None


def find_scrobble_csv(data_dir: Path | str = DEFAULT_DATA_DIR) -> Path | None:
    """쓸 스크로블 CSV. 없으면 None, 후보가 여럿이면 DataFileError."""
    data_dir = Path(data_dir)
    chosen = (_setting("DATA_CSV") or "").strip()
    if chosen:
        path = Path(chosen).expanduser()
        path = path if path.is_absolute() else data_dir / path
        if not path.exists():
            raise DataFileError(f"DATA_CSV 로 정한 파일이 없습니다: {path}")
        return path
    files = sorted(data_dir.glob("*_scrobbles.csv"))
    if len(files) > 1:
        names = ", ".join(f.name for f in files)
        raise DataFileError(f"data 폴더에 스크로블 CSV 가 여러 개 있습니다 ({names}). 하나만 남기거나 .env 에 DATA_CSV=<파일 이름> 을 적어 주세요.")
    return files[0] if files else None

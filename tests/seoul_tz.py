"""이 모듈을 가져오면 날짜 기준 시간대를 서울로 고정한다.
서울 기준 기대값(예: "UTC 15:00 = KST 다음 날 00:00")을 쓰는 테스트가 테스트를 돌리는 컴퓨터의 시간대에 따라 흔들리지 않게 한다.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import timeutil  # noqa: E402

os.environ["TIMEZONE"] = "Asia/Seoul"
timeutil.reset()

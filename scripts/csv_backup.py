#!/usr/bin/env python3
"""스크로블 CSV 백업 (gzip 압축 + 종류별 보관 개수 제한). 데이터를 고치는 모든 스크립트가 이 모듈로 백업한다.

  - make_backup(csv_path, kind): `<csv>.bak_<kind>_<시각>.gz` 를 만들고, 같은 kind 의 오래된 .gz 백업을 정리한다.
    같은 초에 또 만들면 `_2`, `_3` 을 붙여 서로 덮어쓰지 않는다. 압축하면 CSV 한 개가 4분의 1 정도로 줄어든다.
    정리 기준은 개수와 기간 둘 다다: 최근 BACKUP_KEEP 개(기본 5)는 항상 남기고, 그보다 오래된 것도 BACKUP_KEEP_DAYS 일(기본 30)
    안에 만든 것은 남긴다. 둘 다 넘은 것만 지운다 (BACKUP_KEEP_DAYS=0 이면 개수만 본다). 하루에 여러 번 새로고침해도
    한 달 전 백업까지 밀려 지워지지 않는다.
  - 정리/복원 CLI (기본은 dry-run):
        python3 scripts/csv_backup.py list                       # 백업 목록
        python3 scripts/csv_backup.py clean [--apply]            # 옛 압축 안 된 백업 정리: 종류별 최근 N개만 압축해 남기고 지움
        python3 scripts/csv_backup.py restore 파일이름 [--apply]  # 그 백업으로 CSV 를 되돌림 (되돌리기 전 현재 CSV 도 백업)
"""

import argparse
import contextlib
import gzip
import os
import re
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_KEEP = 5
DEFAULT_KEEP_DAYS = 30
_NAME = re.compile(r"\.bak_(?P<kind>[A-Za-z0-9]+)_(?P<stamp>\d{8}_\d{6})(?:_(?P<seq>\d+))?(?P<gz>\.gz)?$")


LOCK_NAME = "scrobbles.lock"
DEFAULT_DATA_DIR = SCRIPT_DIR.parent / "data"
_held = threading.local()


class DataLockTimeout(Exception):
    pass


def argv_data_dir(argv=None):
    """명령줄의 --data-dir (또는 --data-dir=경로) 값. 없으면 None (= 기본 data 폴더).
    잠금은 인자를 해석하기 전에 잡으므로, 스크립트가 처리하는 폴더 옆에 잠금 파일이 놓이도록 미리 들여다본다
    (테스트처럼 다른 폴더를 줄 때 진짜 data/scrobbles.lock 을 잡지 않게)."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    for i, a in enumerate(args):
        if a == "--data-dir" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--data-dir="):
            return a.split("=", 1)[1]
    return None


@contextlib.contextmanager
def data_lock(data_dir=None, timeout: float = 120.0):
    """스크로블 CSV 를 읽고-고치고-쓰는 동안 잡는 공용 잠금 (data/scrobbles.lock).
    정리 스크립트와 서버의 쓰기 기능이 같은 파일을 동시에 고쳐 한쪽 변경이 사라지는 것을 막는다.
    같은 스레드 안에서 다시 잡으면 그대로 통과한다. timeout 초 안에 못 잡으면 DataLockTimeout.
    fcntl 이 없는 OS(Windows)에서는 잠금 없이 진행한다."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    try:
        import fcntl
    except ImportError:                       # Windows
        yield
        return
    data_dir = Path(data_dir or DEFAULT_DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / LOCK_NAME, "a+") as fh:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise DataLockTimeout("다른 작업이 기록 파일을 고치는 중이에요. 끝난 뒤에 다시 시도해 주세요.")
                time.sleep(0.2)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0
            fcntl.flock(fh, fcntl.LOCK_UN)


def keep_count() -> int:
    try:
        return max(1, int(os.environ.get("BACKUP_KEEP", DEFAULT_KEEP)))
    except ValueError:
        return DEFAULT_KEEP


def keep_days() -> int:
    """이 일수 안에 만든 백업은 개수와 상관없이 남긴다. 0 이면 개수만 본다."""
    try:
        return max(0, int(os.environ.get("BACKUP_KEEP_DAYS", DEFAULT_KEEP_DAYS)))
    except ValueError:
        return DEFAULT_KEEP_DAYS


def _sort_key(path: Path):
    m = _NAME.search(path.name)
    return (m.group("stamp"), int(m.group("seq") or 1))


def _age_days(path: Path, now: datetime) -> float:
    stamp = _NAME.search(path.name).group("stamp")
    return (now - datetime.strptime(stamp, "%Y%m%d_%H%M%S")).total_seconds() / 86400


def _compress(src: Path, dest: Path) -> None:
    tmp = dest.with_name(dest.name + ".tmp")
    with open(src, "rb") as fin, gzip.open(tmp, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout)
    tmp.replace(dest)


def list_backups(csv_path: Path, kind: str | None = None) -> list[Path]:
    """csv_path 의 백업을 오래된 것부터 정렬해 돌려준다 (압축/비압축 모두)."""
    found = []
    for p in csv_path.parent.glob(csv_path.name + ".bak_*"):
        m = _NAME.search(p.name)
        if m and (kind is None or m.group("kind") == kind):
            found.append(p)
    return sorted(found, key=_sort_key)


def make_backup(csv_path: Path, kind: str) -> Path:
    """CSV 를 압축해 백업하고, 같은 종류의 오래된 압축 백업은 BACKUP_KEEP 개만 남기고 지운다.
    압축 안 된 옛 백업은 여기서 건드리지 않는다 (clean 으로 확인 후 정리)."""
    csv_path = Path(csv_path)
    now = datetime.now()
    stamp = now.strftime("%Y%m%d_%H%M%S")
    backup, seq = csv_path.with_name(f"{csv_path.name}.bak_{kind}_{stamp}.gz"), 1
    while backup.exists():                                    # 같은 초에 만든 백업을 덮어쓰지 않는다
        seq += 1
        backup = csv_path.with_name(f"{csv_path.name}.bak_{kind}_{stamp}_{seq}.gz")
    _compress(csv_path, backup)
    mine = [p for p in list_backups(csv_path, kind) if p.suffix == ".gz"]
    days = keep_days()
    for old in mine[:-keep_count()]:                          # 최근 N개는 항상 남긴다
        if days and _age_days(old, now) < days:               # 그보다 오래됐어도 기간 안이면 남긴다
            continue
        old.unlink()
    return backup


def read_backup(path: Path) -> bytes:
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as f:
            return f.read()
    return path.read_bytes()


def restore_backup(csv_path: Path, backup: Path) -> Path:
    """backup 내용으로 csv_path 를 되돌린다. 되돌리기 전 현재 CSV 는 'prerestore' 백업으로 남긴다."""
    csv_path, backup = Path(csv_path), Path(backup)
    safety = make_backup(csv_path, "prerestore")
    tmp = csv_path.with_name(csv_path.name + ".restoring")
    tmp.write_bytes(read_backup(backup))
    tmp.replace(csv_path)
    return safety


def plan_clean(csv_path: Path) -> dict:
    """종류별로 최근 N개를 남기고 나머지는 지울 계획. 남기는 것 중 압축 안 된 것은 압축 대상."""
    keep = keep_count()
    by_kind: dict[str, list[Path]] = {}
    for p in list_backups(csv_path):
        by_kind.setdefault(_NAME.search(p.name).group("kind"), []).append(p)
    delete, compress = [], []
    for paths in by_kind.values():
        delete += paths[:-keep]
        compress += [p for p in paths[-keep:] if p.suffix != ".gz"]
    return {"delete": delete, "compress": compress}


def apply_clean(plan: dict) -> None:
    for p in plan["compress"]:
        _compress(p, p.with_name(p.name + ".gz"))
        p.unlink()
    for p in plan["delete"]:
        p.unlink()


def _size(paths) -> float:
    return sum(p.stat().st_size for p in paths) / 1e6


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["list", "clean", "restore"])
    parser.add_argument("name", nargs="?", help="restore 할 백업 파일 이름")
    parser.add_argument("--apply", action="store_true", help="실제로 반영 (기본은 dry-run)")
    args = parser.parse_args()

    sys.path.insert(0, str(SCRIPT_DIR))
    import preprocess as pp  # noqa: E402  (find_data_csv 재사용)

    csv_path = pp.find_data_csv(SCRIPT_DIR.parent / "data")
    if not csv_path:
        sys.exit("data 폴더에서 스크로블 CSV 를 찾지 못했어요.")

    if args.action == "list":
        for p in list_backups(csv_path):
            print(f"{p.stat().st_size / 1e6:6.2f}MB  {p.name}")
        return

    if args.action == "clean":
        plan = plan_clean(csv_path)
        print(f"종류별 최근 {keep_count()}개만 남깁니다.")
        print(f"  지울 백업 {len(plan['delete'])}개 ({_size(plan['delete']):.1f}MB)")
        for p in plan["delete"]:
            print(f"    - {p.name}")
        print(f"  압축할 백업 {len(plan['compress'])}개 ({_size(plan['compress']):.1f}MB → 약 {_size(plan['compress']) / 4:.1f}MB)")
        if args.apply:
            apply_clean(plan)
            print("정리했어요.")
        else:
            print("(dry-run) 실제로 정리하려면 --apply 를 붙이세요.")
        return

    if not args.name:
        sys.exit("restore 할 백업 파일 이름을 적어 주세요. (list 로 확인)")
    backup = csv_path.parent / args.name
    if not backup.exists() or not _NAME.search(backup.name):
        sys.exit(f"백업 파일을 찾지 못했어요: {args.name}")
    if not args.apply:
        print(f"{backup.name} 로 {csv_path.name} 을 되돌립니다. (dry-run) 실제로 하려면 --apply 를 붙이세요.")
        return
    safety = restore_backup(csv_path, backup)
    print(f"되돌렸어요. 되돌리기 전 CSV 는 {safety.name} 로 남겼어요.")


if __name__ == "__main__":
    with data_lock():
        main()

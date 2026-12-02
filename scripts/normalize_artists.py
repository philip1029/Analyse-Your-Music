# -*- coding: utf-8 -*-
"""
normalize_artists.py

Apple 기록(A)과 Last.fm 기록(L)이 같은 아티스트를 대소문자·띄어쓰기만 다르게 적어서
(예: Have A Nice Life / Have a Nice Life) 앱이 서로 다른 아티스트로 세는 문제를 고친다.
통일할 이름은 **Last.fm(L)이 쓰는 표기**다.

규칙
----
  - 합치는 대상: NFKC + 소문자 + 공백 제거한 키가 같은 이름들. 이 키는 구두점·괄호·feat. 를
    바꾸지 않으므로 "OutKast"와 "Outkast featuring ..." 같은 이름이나 공동 크레딧은 합치지 않는다.
  - 통일 이름: 묶음 안에서 L 행에 가장 많이 쓰인 표기 (동률이면 전체 행 수, 그다음 사전순).
    L 행이 하나도 없는 묶음은 Last.fm 표기를 알 수 없으므로 건드리지 않는다.
  - data/rules/artist_keep_separate.txt 에 적힌 이름은 합치기에서 제외한다 (이름 변경도, 통일 이름 후보도 아님).
  - data/rules/artist_merge.txt 에 "변형 -> 통일 이름"으로 적은 이름은 철자 규칙과 상관없이 수동으로 합친다
    (예: 같은 아티스트의 한글·영문 표기). 통일 이름은 Last.fm 이 쓰는 표기로 적는다.
  - source 열은 바꾸지 않는다. 기본은 dry-run, --apply 를 주면 백업(.bak_artistnorm_*)을 만들고
    data/artist_normalize_log.csv 에 바뀐 행을 남기며 data/artist_canonical.txt(변형 -> 통일 이름)를
    갱신한다. 제거 기록(preprocess_removed.csv)의 artist 도 같은 규칙으로 맞춘다.

사용법
------
    python3 scripts/normalize_artists.py            # dry-run
    python3 scripts/normalize_artists.py --apply
"""

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent / "backend"))
from app import rules  # noqa: E402  (규칙 파일의 위치: data/rules/)
import preprocess as pp  # noqa: E402  (read_csv / write_csv_atomic 재사용)
from csv_backup import make_backup  # noqa: E402
from sources import baseline_count  # noqa: E402

ROOT = SCRIPT_DIR.parent
KEEP_SEPARATE_FILE = rules.path("artist_keep_separate.txt")     # 사용자 규칙 (data/rules/)
MANUAL_MERGE_FILE = rules.path("artist_merge.txt")              # 사용자 규칙 (data/rules/)
CANONICAL_NAME = "artist_canonical.txt"                         # 이 스크립트가 만드는 결과: 처리하는 data 폴더에 둔다
LOG_FIELDS = ["uts", "utc_time", "track", "source", "old_artist", "new_artist", "rule", "changed_at"]
PENDING_FIELDS = ["uts", "utc_time", "track", "source", "artist", "wanted_artist", "reason"]


def simple_key(name):
    """대소문자·띄어쓰기만 무시하는 비교 키."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(name)).lower())


def load_keep_separate(path):
    names = set()
    if path and Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                names.add(line)
    return names


def load_manual_merges(path):
    """'변형 -> 통일 이름' 형식의 수동 합치기 목록. 주석(#)과 빈 줄은 무시한다."""
    merges = {}
    if path and Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "->" in line:
                v, c = line.split("->", 1)
                if v.strip() and c.strip() and v.strip() != c.strip():
                    merges[v.strip()] = c.strip()
    return merges


def apply_manual_merges(mapping, groups, stats, manual, allow_new=frozenset()):
    """수동 목록을 mapping 에 더한다. 데이터에 실제로 있는 이름만, 통일 이름이 이미 다른 이름으로 바뀌면 그쪽을 따른다.
    allow_new: 데이터에 아직 없어도 통일 이름으로 받아들일 새 이름들 ("이름 바꾸기"에서만 넘긴다). 오타로 적힌 규칙이 엉뚱한 새 이름을
    만들지 않도록 평소에는 비어 있고, 한 번 적용되면 새 이름이 데이터에 생겨서 이후 실행은 이 목록 없이도 같은 규칙이 먹는다."""
    applied = set()
    for v, c in manual.items():
        if v not in stats or (c not in stats and c not in allow_new):
            continue
        final = mapping.get(c, c)
        if v == final:
            continue
        mapping[v] = final
        groups.append((final, [v]))
        applied.add(v)
    return applied


def build_mapping(stats, keep_separate=frozenset()):
    """
    stats: {아티스트: {소스("A"/"L"/"M"…): 행 수}} (없는 소스는 0으로 본다)
    반환: (mapping {변형: 통일 이름}, groups [(통일 이름, [변형들])], skipped_no_lastfm [묶음])
    """
    by_key = defaultdict(list)
    for name in stats:
        if not name or name in keep_separate:
            continue
        by_key[simple_key(name)].append(name)
    mapping, groups, skipped = {}, [], []
    for names in by_key.values():
        if len(names) < 2:
            continue
        l_counts = {n: baseline_count(stats[n]) for n in names}      # 기준 기록(L·B) 수
        if not any(l_counts.values()):
            skipped.append(sorted(names))                       # Last.fm 표기를 알 수 없음
            continue
        canonical = sorted(names, key=lambda n: (-l_counts[n], -sum(stats[n].values()), n))[0]
        variants = sorted(n for n in names if n != canonical)
        for v in variants:
            mapping[v] = canonical
        groups.append((canonical, variants))
    return mapping, groups, skipped


def main():
    ap = argparse.ArgumentParser(description="아티스트 표기를 Last.fm 표기로 통일 (기본 dry-run)")
    ap.add_argument("--data-dir", default=str(pp.DEFAULT_DATA_DIR))
    ap.add_argument("--keep-separate", default=str(KEEP_SEPARATE_FILE))
    ap.add_argument("--manual-merge", default=str(MANUAL_MERGE_FILE))
    ap.add_argument("--canonical-file", default=None, help="적용한 변형 -> 통일 이름을 기록할 파일 (기본: <data-dir>/artist_canonical.txt)")
    ap.add_argument("--allow-new", action="append", default=[], metavar="NAME",
                    help="데이터에 없는 새 이름도 통일 이름으로 허용 (이름 바꾸기). 여러 번 줄 수 있다")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true", help="마지막 줄에 결과를 JSON 한 줄로도 출력 (앱이 읽는 용도)")
    args = ap.parse_args()
    rules.migrate()                                           # 없는 규칙 파일 준비 (옛 config/ 의 규칙은 data/rules/ 로 옮긴다)
    rules.migrate_generated(args.data_dir)
    if not args.canonical_file:
        args.canonical_file = str(Path(args.data_dir) / CANONICAL_NAME)

    def result(**kw):
        if args.json:
            print(json.dumps(kw, ensure_ascii=False))

    csv_path = pp.find_data_csv(args.data_dir)
    if not csv_path:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    header, rows = pp.read_csv(csv_path)

    stats = defaultdict(Counter)                    # 소스(A/L/M…)별 행 수 — 모르는 소스가 있어도 깨지지 않는다
    for r in rows:
        if r.get("artist"):
            stats[r["artist"]][r.get("source", "L")] += 1
    keep = load_keep_separate(args.keep_separate)
    mapping, groups, skipped = build_mapping(stats, keep)
    manual_applied = apply_manual_merges(mapping, groups, stats, load_manual_merges(args.manual_merge), set(args.allow_new))

    changed = Counter()
    for r in rows:
        if r.get("artist") in mapping:
            changed[r.get("source", "L")] += 1
    print(f"[{'apply' if args.apply else 'dry-run'}] {csv_path.name}: 합칠 묶음 {len(groups)}개, 이름이 바뀌는 행 {sum(changed.values())} "
          f"(A {changed['A']}, L {changed['L']})")
    print(f"  예외(그대로 둠): {sorted(keep)}")
    if skipped:
        print(f"  Last.fm 표기가 없어 건드리지 않은 묶음: {skipped}")
    print("  통일 결과 (변형 -> 통일 이름, 바뀌는 행 수):")
    for canonical, variants in sorted(groups, key=lambda g: -sum(sum(stats[v].values()) for v in g[1])):
        for v in variants:
            print(f"    '{v}' -> '{canonical}'  ({sum(stats[v].values())}행)")
    changed_rows = sum(changed.values())
    if not args.apply:
        print("  (dry-run: 파일은 수정하지 않았습니다. 반영하려면 --apply)")
        result(applied=False, changed_rows=changed_rows, groups=len(groups))
        return
    if changed_rows == 0:                     # 바꿀 행이 없으면 백업·기록도 만들지 않는다 (새로고침 때마다 돌려도 조용하다)
        print("  바꿀 행이 없습니다.")
        result(applied=True, changed_rows=0, groups=len(groups), backup=None)
        return

    # 이름을 바꾸면 이미 있는 행과 키(uts+artist+track)가 같아지는 행은 바꾸지 않고 그대로 둔다 (예전에는 이 한 행 때문에 전체가 멈췄다).
    # 건너뛴 행은 보류 목록(artist_normalize_pending.csv)에 남긴다. 어느 쪽을 건너뛸지 정하는 규칙은 결정적이다: 바뀌지 않는 행이 항상 이긴다.
    fixed = {(r["uts"], r.get("artist"), r["track"]) for r in rows if r.get("artist") not in mapping}
    new_rows, used, pending, renamed = [], set(fixed), [], []
    for r in rows:
        nr = dict(r)
        if nr.get("artist") in mapping:
            wanted = mapping[nr["artist"]]
            k = (nr["uts"], wanted, nr["track"])
            if k in used:
                pending.append({"uts": r["uts"], "utc_time": r.get("utc_time", ""), "track": r["track"], "source": r.get("source", ""),
                                "artist": r["artist"], "wanted_artist": wanted, "reason": "duplicate_key"})
                used.add((r["uts"], r["artist"], r["track"]))
            else:
                nr["artist"] = wanted
                used.add(k)
                renamed.append(r)
        new_rows.append(nr)
    pending_path = Path(args.data_dir) / "artist_normalize_pending.csv"
    if pending or pending_path.exists():                                # 보류 목록은 매번 지금 상태로 다시 쓴다 (없고 파일도 없으면 만들지 않는다)
        pp.write_csv_atomic(pending_path, PENDING_FIELDS, pending)
    if pending:
        print(f"  보류: 이름을 바꾸면 같은 키가 겹치는 {len(pending)}행은 그대로 뒀습니다 ({pending_path.name})")
    if not renamed:
        print("  실제로 바꿀 행이 없습니다.")
        result(applied=True, changed_rows=0, groups=len(groups), backup=None, pending=len(pending))
        return

    backup = make_backup(csv_path, "artistnorm")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_path = Path(args.data_dir) / "artist_normalize_log.csv"
    old_log = []
    if log_path.exists():
        with open(log_path, newline="", encoding="utf-8-sig") as f:
            old_log = list(csv.DictReader(f))
    new_log = [{"uts": r["uts"], "utc_time": r.get("utc_time", ""), "track": r["track"], "source": r.get("source", ""),
                "old_artist": r["artist"], "new_artist": mapping[r["artist"]],
                "rule": "manual_merge" if r["artist"] in manual_applied else "case_space_to_lastfm",
                "changed_at": now} for r in renamed]
    pp.write_csv_atomic(csv_path, header, new_rows)
    pp.write_csv_atomic(log_path, LOG_FIELDS, old_log + new_log)

    # 제거 기록의 artist 도 같은 이름으로 맞춘다 (나중에 provisional 행을 되살릴 때 표기가 다시 갈라지지 않게)
    ledger_path = Path(args.data_dir) / "preprocess_removed.csv"
    n_ledger = 0
    if ledger_path.exists():
        with open(ledger_path, newline="", encoding="utf-8-sig") as f:
            ledger = list(csv.DictReader(f))
        for r in ledger:
            if r.get("artist") in mapping:
                r["artist"] = mapping[r["artist"]]
                n_ledger += 1
        if n_ledger:
            pp.write_csv_atomic(ledger_path, pp.LEDGER_FIELDS, ledger)

    # 이전 실행에서 적용한 변형도 보존하도록 기존 목록에 합친다 (덮어쓰면 앞선 기록이 사라진다)
    merged = {}
    canonical_file = Path(args.canonical_file)
    if canonical_file.exists():
        for line in canonical_file.read_text(encoding="utf-8").splitlines():
            if "->" in line and not line.lstrip().startswith("#"):
                v, c = line.split("->", 1)
                merged[v.strip()] = c.strip()
    merged.update(mapping)
    lines = ["# normalize_artists.py 가 만든 목록: 변형 -> Last.fm 표기 (대소문자·띄어쓰기 규칙 + data/rules/artist_merge.txt 수동 목록)"]
    lines += [f"{v} -> {c}" for v, c in sorted(merged.items())]
    canonical_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  반영 완료: {len(new_log)}행 (백업: {backup.name}, 기록: {log_path.name}, 설정: {canonical_file.name}, "
          f"제거 기록 {n_ledger}행 갱신)")
    result(applied=True, changed_rows=len(new_log), groups=len(groups), pending=len(pending), backup=backup.name,
           merges=[{"variant": v, "canonical": c} for c, vs in groups for v in vs])


if __name__ == "__main__":
    from csv_backup import argv_data_dir, data_lock
    with data_lock(argv_data_dir()):          # 다른 정리 작업·앱의 쓰기와 동시에 CSV 를 고치지 않게
        main()

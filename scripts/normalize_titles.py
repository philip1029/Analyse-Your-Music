# -*- coding: utf-8 -*-
"""
normalize_titles.py

Apple 기록(A)과 Last.fm 기록(L)이 같은 곡/앨범 제목을 대소문자·띄어쓰기만 다르게 적어서
(예: "Shine On You Crazy Diamond" / "Shine on You Crazy Diamond") 앱이 서로 다른 곡으로 세는 문제를 고친다.
통일할 표기는 **Last.fm(L)이 쓰는 표기**다. (normalize_artists.py 의 곡/앨범 버전)

규칙
----
  - 같은 아티스트(표기가 정확히 같은 행들) 안에서만 비교한다. 다른 아티스트의 같은 이름 곡은 건드리지 않는다.
  - 합치는 대상: NFKC + 소문자 + 공백 제거한 키가 같은 제목들 (… 와 ..., 전각/반각 문자도 같은 제목으로 본다).
    구두점·괄호·feat. 는 지우지 않으므로 "Intro"와 "Intro (Live)" 같은 다른 제목은 합치지 않는다.
  - 통일 표기: 묶음 안에서 L 행에 가장 많이 쓰인 표기 (동률이면 전체 행 수, 그다음 사전순).
    L 행이 하나도 없는 묶음은 Last.fm 표기를 알 수 없으므로 건드리지 않는다.
  - data/rules/title_merge.txt 에 "곡|앨범 :: 아티스트 :: 변형 -> 통일 표기" 로 적은 제목은 철자 규칙과 상관없이 직접 합친다
    (예: 같은 앨범의 한글·영문 표기. 앱의 "앨범·곡 병합" 화면이 이 파일을 쓴다). 통일 표기는 Last.fm 이 쓰는 표기로 적는다.
  - source 열은 바꾸지 않는다. 기본은 dry-run, --apply 를 주면 백업(.bak_titlenorm_*)을 만들고
    data/title_normalize_log.csv 에 바뀐 행을 남긴다. 제거 기록(preprocess_removed.csv)의 제목도 같은
    규칙으로 맞춘다. 바꾼 뒤 같은 키(uts+artist+track)가 중복되면 아무것도 쓰지 않고 중단한다.

사용법
------
    python3 scripts/normalize_titles.py            # dry-run
    python3 scripts/normalize_titles.py --apply
    python3 scripts/normalize_titles.py --apply --json   # 결과를 JSON 한 줄로 (최신 스크롭 불러오기 버튼이 사용)

바꿀 행이 없으면 --apply 여도 백업·기록·파일 쓰기를 하지 않는다 (버튼을 누를 때마다 백업이 쌓이지 않도록).
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent / "backend"))
from app import rules  # noqa: E402  (규칙 파일의 위치: data/rules/)
import preprocess as pp  # noqa: E402  (read_csv / write_csv_atomic 재사용)
from csv_backup import make_backup  # noqa: E402
from normalize_artists import simple_key  # noqa: E402
from sources import baseline_count  # noqa: E402

FIELDS = ("track", "album")
LOG_FIELDS = ["uts", "utc_time", "artist", "source", "field", "old_title", "new_title", "rule", "changed_at", "track"]
PENDING_FIELDS = ["uts", "utc_time", "artist", "source", "track", "album", "wanted_track", "wanted_album", "reason"]
MANUAL_MERGE_FILE = rules.path("title_merge.txt")        # 사용자 규칙 (data/rules/)
KIND_TO_FIELD = {"track": "track", "album": "album", "곡": "track", "앨범": "album"}


def load_manual_title_merges(path):
    """'곡|앨범 :: 아티스트 :: 변형 -> 통일 표기' 형식의 직접 합치기 목록. 반환: {(필드, 아티스트, 변형): 통일 표기}."""
    merges = {}
    if path and Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(" :: ", 2)
            if len(parts) != 3 or " -> " not in parts[2] or parts[0].strip() not in KIND_TO_FIELD:
                continue
            v, c = parts[2].split(" -> ", 1)
            if v.strip() and c.strip() and v.strip() != c.strip():
                merges[(KIND_TO_FIELD[parts[0].strip()], parts[1].strip(), v.strip())] = c.strip()
    return merges


def apply_manual_title_merges(rows, maps, groups, manual):
    """직접 합치기를 mapping 에 더한다. 그 아티스트의 기록에 변형 제목이 실제로 있을 때만. 통일 표기가 자동 규칙으로 다시 바뀌면 그쪽을 따른다."""
    present = {f: {(r.get("artist", ""), r.get(f, "")) for r in rows} for f in FIELDS}
    applied = {f: set() for f in FIELDS}
    for (f, artist, v), c in manual.items():
        if (artist, v) not in present[f]:
            continue
        final = maps[f].get((artist, c), c)
        if v == final:
            continue
        maps[f][(artist, v)] = final
        groups[f].append((artist, final, [v]))
        applied[f].add((artist, v))
    return applied


def build_title_mapping(rows, field):
    """
    반환: (mapping {(아티스트, 변형): 통일 표기}, groups [(아티스트, 통일 표기, [변형들])], skipped [(아티스트, [표기들])])
    """
    stats = defaultdict(lambda: defaultdict(Counter))     # (아티스트, 키) -> 표기 -> 소스별 행 수
    for r in rows:
        t = r.get(field, "")
        if t:
            stats[(r.get("artist", ""), simple_key(t))][t][r.get("source", "L")] += 1
    mapping, groups, skipped = {}, [], []
    for (artist, _), titles in stats.items():
        if len(titles) < 2:
            continue
        l_count = {t: baseline_count(s) for t, s in titles.items()}      # 기준 기록(L·B) 수
        if not any(l_count.values()):
            skipped.append((artist, sorted(titles)))
            continue
        total = {t: sum(s.values()) for t, s in titles.items()}
        canonical = sorted(titles, key=lambda t: (-l_count[t], -total[t], t))[0]
        variants = sorted(t for t in titles if t != canonical)
        for v in variants:
            mapping[(artist, v)] = canonical
        groups.append((artist, canonical, variants))
    return mapping, groups, skipped


def main():
    ap = argparse.ArgumentParser(description="곡/앨범 제목 표기를 Last.fm 표기로 통일 (기본 dry-run)")
    ap.add_argument("--data-dir", default=str(pp.DEFAULT_DATA_DIR))
    ap.add_argument("--manual-merge", default=str(MANUAL_MERGE_FILE))
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true", help="결과를 JSON 한 줄로만 출력")
    args = ap.parse_args()
    rules.migrate()                                           # 없는 규칙 파일 준비 (옛 config/ 의 규칙은 data/rules/ 로 옮긴다)

    csv_path = pp.find_data_csv(args.data_dir)
    if not csv_path:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    header, rows = pp.read_csv(csv_path)

    maps, groups, skipped = {}, {}, {}
    for f in FIELDS:
        maps[f], groups[f], skipped[f] = build_title_mapping(rows, f)
    manual_applied = apply_manual_title_merges(rows, maps, groups, load_manual_title_merges(args.manual_merge))

    changed = {f: Counter() for f in FIELDS}
    for r in rows:
        for f in FIELDS:
            if (r.get("artist", ""), r.get(f, "")) in maps[f]:
                changed[f][r.get("source", "L")] += 1
    n_changed = {f: sum(changed[f].values()) for f in FIELDS}
    result = {"applied": False, "tracks": n_changed["track"], "albums": n_changed["album"], "backup": None}
    if not args.json:
        print(f"[{'apply' if args.apply else 'dry-run'}] {csv_path.name}")
        for f in FIELDS:
            print(f"  {f}: 합칠 묶음 {len(groups[f])}개, 이름이 바뀌는 행 {n_changed[f]} (A {changed[f]['A']}, L {changed[f]['L']}), "
                  f"Last.fm 표기가 없어 건드리지 않은 묶음 {len(skipped[f])}개")
            top = sorted(groups[f], key=lambda g: -sum(1 for r in rows if r.get("artist", "") == g[0] and r.get(f) in g[2]))[:8]
            for artist, canonical, variants in top:
                print(f"    [{artist[:24]}] {variants} -> '{canonical}'")
    if not args.apply or not any(n_changed.values()):
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        elif not args.apply:
            print("  (dry-run: 파일은 수정하지 않았습니다. 반영하려면 --apply)")
        else:
            print("  바꿀 행이 없어 파일을 수정하지 않았습니다.")
        return

    # 제목을 바꾸면 이미 있는 행과 키(uts+artist+track)가 같아지는 행은 바꾸지 않고 그대로 둔다 (예전에는 이 한 행 때문에 전체가 멈췄다).
    # 건너뛴 행은 보류 목록(title_normalize_pending.csv)에 남긴다. 바뀌지 않는 행이 항상 이긴다 (결정적).
    def renamed_row(r):
        nr, hits = dict(r), []
        for f in FIELDS:
            new = maps[f].get((r.get("artist", ""), r.get(f, "")))
            if new:
                nr[f] = new
                hits.append((f, new))
        return nr, hits

    candidates = [renamed_row(r) for r in rows]
    fixed = {(r["uts"], r.get("artist", ""), r["track"]) for r, (_, hits) in zip(rows, candidates) if not hits}
    new_rows, used, log, pending = [], set(fixed), [], []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for r, (nr, hits) in zip(rows, candidates):
        if not hits:
            new_rows.append(dict(r))
            continue
        k = (nr["uts"], nr.get("artist", ""), nr["track"])
        if k in used:
            pending.append({"uts": r["uts"], "utc_time": r.get("utc_time", ""), "artist": r.get("artist", ""), "source": r.get("source", ""),
                            "track": r["track"], "album": r.get("album", ""), "wanted_track": nr["track"], "wanted_album": nr.get("album", ""),
                            "reason": "duplicate_key"})
            used.add((r["uts"], r.get("artist", ""), r["track"]))
            new_rows.append(dict(r))
            continue
        used.add(k)
        for f, new in hits:
            log.append({"uts": r["uts"], "utc_time": r.get("utc_time", ""), "artist": r.get("artist", ""), "source": r.get("source", ""),
                        "field": f, "old_title": r[f], "new_title": new, "track": r.get("track", ""),
                        "rule": "manual_merge" if (r.get("artist", ""), r[f]) in manual_applied[f] else "case_space_to_lastfm", "changed_at": now})
        new_rows.append(nr)
    pending_path = Path(args.data_dir) / "title_normalize_pending.csv"
    if pending or pending_path.exists():                                # 보류 목록은 매번 지금 상태로 다시 쓴다 (없고 파일도 없으면 만들지 않는다)
        pp.write_csv_atomic(pending_path, PENDING_FIELDS, pending)
    result["pending"] = len(pending)
    if pending:
        print(f"  보류: 제목을 바꾸면 같은 키가 겹치는 {len(pending)}행은 그대로 뒀습니다 ({pending_path.name})", file=sys.stderr if args.json else sys.stdout)
    if not log:
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print("  실제로 바꿀 행이 없어 파일을 수정하지 않았습니다.")
        return

    backup = make_backup(csv_path, "titlenorm")
    log_path = Path(args.data_dir) / "title_normalize_log.csv"
    old_log = []
    if log_path.exists():
        with open(log_path, newline="", encoding="utf-8-sig") as fh:
            old_log = list(csv.DictReader(fh))
    pp.write_csv_atomic(csv_path, header, new_rows)
    pp.write_csv_atomic(log_path, LOG_FIELDS, old_log + log)

    # 제거 기록의 제목도 맞춘다 (나중에 provisional 행을 되살릴 때 표기가 다시 갈라지지 않게)
    ledger_path = Path(args.data_dir) / "preprocess_removed.csv"
    n_ledger = 0
    if ledger_path.exists():
        with open(ledger_path, newline="", encoding="utf-8-sig") as fh:
            ledger = list(csv.DictReader(fh))
        for r in ledger:
            for f in FIELDS:
                new = maps[f].get((r.get("artist", ""), r.get(f, "")))
                if new:
                    r[f] = new
                    n_ledger += 1
        if n_ledger:
            pp.write_csv_atomic(ledger_path, pp.LEDGER_FIELDS, ledger)
    result.update(applied=True, backup=backup.name, ledger=n_ledger)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"  반영 완료: {len(log)}건 (백업: {backup.name}, 기록: {log_path.name}, 제거 기록 {n_ledger}건 갱신)")


if __name__ == "__main__":
    from csv_backup import argv_data_dir, data_lock
    with data_lock(argv_data_dir()):          # 다른 정리 작업·앱의 쓰기와 동시에 CSV 를 고치지 않게
        main()

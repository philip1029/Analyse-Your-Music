# -*- coding: utf-8 -*-
"""
dedupe_al_doubles.py

같은 재생이 Apple 재생 로그 행(A)과 스크로블러 행(L, ListenBrainz 의 B 포함)으로 **두 번** 들어간 것을 정리한다.
기존 dedupe_apple_twins.py 는 두 행이 120초 안에 있을 때만 짝지었는데, Last.fm 앱의 수동 스캔이 붙인 L 시각은
실제와 수 분~수십 분 어긋나는 경우가 많아 그 이중 기록이 남아 있었다 (2026-12 감사: 약 2,400개).

근거와 규칙 (결정적, AI 없음)
------------------------------
  1. 대상: (곡, 한국 날짜)마다 우리 기록 수(A + L/B)가 그날 Apple 로그의 실제 재생 세션 수보다 **많은** 경우만.
     - 세션은 A 행을 만든 것과 같은 규칙: PLAY_END 조각을 이어 붙여 곡 길이의 50% 또는 240초 이상 (fill_apple_gaps 와 동일).
     - 곡 이름은 대소문자·기호를 무시하고, 제목 통일로 바뀐 이름(title_normalize_log.csv 의 옛 이름)도 같은 곡으로 센다.
     - Apple 라이브러리에 있는 카탈로그 곡만 (Apple 로그가 볼 수 없는 곡·라이브러리에 없는 곡은 건드리지 않는다).
     - 그날 A 행과 L/B 행이 모두 있어야 한다. 로그가 끝나는 날(일부만 기록된 날) 이후는 보지 않는다.
  2. 지우는 개수: 그 초과분까지만.
  3. 지우는 행: L/B 행 (A 행은 Apple 로그가 실제로 잰 시각이라 남긴다. 표기는 이미 통일돼 있다).
       - 먼저 A 행으로 이미 기록된 Apple 세션을 지우고, 남은 Apple 세션(그 재생은 L 로만 기록됨)마다 가장 가까운 L 을 짝지어 **남긴다**.
       - 짝이 없는 L 중에서 초과분만큼 지운다. 우선순위: ① 그 L 시각에 Apple 이 다른 곡을 재생 중 (L 시각이 실제가 아님)
         ② 같은 곡 A 행과 가까운 순
  4. 보류: L 시각 앞뒤 HOLD_WINDOW(30분) 안에 Apple 재생이 하나도 없으면 다른 기기에서 따로 들었을 수 있으므로 지우지 않는다.

기본은 dry-run (data/al_double_candidates.csv 에 지울 행·보류 행을 쓴다). --apply 면 백업(.bak_aldouble_*) 후 지우고,
data/al_double_log.csv 와 전처리 제거 기록(preprocess_removed.csv, rule=apple:al_double)에 남긴다
(제거 기록에 있으면 ListenBrainz 받기·Last.fm 내보내기 가져오기가 같은 재생을 다시 넣지 않는다).
되돌리기: python3 scripts/csv_backup.py restore <백업 파일> --apply

앱의 "🔄 최신 스크롭 불러오기"가 표기 통일 다음에 --apply --if-needed 로 자동으로 돌린다
(Apple 데이터가 없으면 건너뛰고, 마지막 정리 뒤로 Apple 내보내기와 판정 범위의 기록이 그대로면 로그를 읽지 않고 끝낸다:
상태는 data/al_double_state.json). export_listenbrainz.py 는 정리하지 않은 이중 기록이 있으면 파일을 만들지 않는다.

사용법
------
    python3 scripts/dedupe_al_doubles.py            # dry-run
    python3 scripts/dedupe_al_doubles.py --apply
"""

import argparse
import bisect
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(ROOT / "backend"))
import preprocess as pp  # noqa: E402
from csv_backup import make_backup  # noqa: E402
from sources import BASELINE_SOURCES  # noqa: E402
from app import pipeline_settings as ps  # noqa: E402  (기준값: data/rules/pipeline.txt)
from app.analysis.keys import name_key  # noqa: E402
from app import timeutil  # noqa: E402

HOLD_WINDOW = ps.get("al_hold_window")   # L 시각 앞뒤 이 초 안에 Apple 재생이 없으면 보류 (기본 1800)
EDGE = ps.get("al_edge")                 # "다른 곡 재생 중" 판정에서 세션 시작·끝 여유(초) (기본 5)
CLAIM = ps.get("al_claim")               # A 행이 이 초 안의 Apple 세션을 기록한 것으로 본다 (A 는 세션 시작 시각으로 만든다) (기본 60)
CANDIDATE_FIELDS = ["action", "reason", "uts", "kst_time", "artist", "album", "track", "source", "nearest_a_uts", "gap_to_a_s",
                    "day_ours", "day_apple_sessions"]
LOG_FIELDS = ["uts", "utc_time", "artist", "album", "track", "source", "reason", "nearest_a_uts", "gap_to_a_s", "removed_at"]


def kst_day(u):
    """UNIX 초가 설정한 시간대(.env 의 TIMEZONE)에서 어느 날인지. (이름은 옛 KST 고정 때 것을 유지한다)"""
    return timeutil.day_of(u)


def title_aliases(log_rows):
    """제목 통일 기록 → {새 이름 키: {옛 이름 키들}} (여러 번 바뀐 이름도 따라간다)."""
    alias = defaultdict(set)
    for r in log_rows:
        if r.get("field") == "track" and r.get("old_title") and r.get("new_title"):
            alias[name_key(r["new_title"])].add(name_key(r["old_title"]))
    for _ in range(3):
        for new, olds in list(alias.items()):
            for o in list(olds):
                alias[new] |= alias.get(o, set())
    return alias


class AppleSessions:
    """Apple 재생 세션: (곡 키, 날짜)별 개수와, 시각으로 찾는 구간 목록."""

    def __init__(self, sessions, alias):
        self.alias = alias
        seen, self.count, self.times = set(), Counter(), defaultdict(list)
        iv = []
        for s in sessions:
            k = name_key(s["track"])
            if (s["uts"], k) in seen:              # 같은 재생이 앨범 표기만 다르게 두 번 (duplicate_session)
                continue
            seen.add((s["uts"], k))
            self.count[(k, kst_day(s["uts"]))] += 1
            self.times[(k, kst_day(s["uts"]))].append(s["uts"])
            iv.append((s["uts"], s["uts"] + int(s.get("play_s") or 0), k))
        iv.sort()
        self.iv, self.starts = iv, [x[0] for x in iv]
        self.maxlen = max((x[1] - x[0] for x in iv), default=0)
        self.last_uts = self.starts[-1] if self.starts else None

    def sessions_for(self, key, day):
        return self.count.get((key, day), 0) + sum(self.count.get((o, day), 0) for o in self.alias.get(key, ()) if o != key)

    def session_times(self, key, day):
        out = list(self.times.get((key, day), []))
        for o in self.alias.get(key, ()):
            if o != key:
                out += self.times.get((o, day), [])
        return sorted(out)

    def playing_other(self, t, key):
        same = {key} | self.alias.get(key, set())
        lo = bisect.bisect_left(self.starts, t - self.maxlen)
        hi = bisect.bisect_right(self.starts, t)
        return any(st + EDGE <= t < en - EDGE and k not in same for st, en, k in self.iv[lo:hi])

    def active_near(self, t, window=HOLD_WINDOW):
        i = bisect.bisect_left(self.starts, t - window)
        return i < len(self.starts) and self.starts[i] <= t + window


def plan(rows, apple, catalog, log_end_uts):
    """반환: (remove [(행 인덱스, 정보)], hold [(행 인덱스, 정보)], stats)."""
    end_day = kst_day(log_end_uts) if log_end_uts else None
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        u = str(r.get("uts", "")).strip()
        if not u.isdigit() or not (r.get("track") or "").strip():
            continue
        src = r.get("source") or "L"
        if src != "A" and src not in BASELINE_SOURCES:
            continue
        day = kst_day(u)
        if end_day is None or day >= end_day:              # 로그가 끝나는 날(일부만 기록됨)과 그 뒤는 판단하지 않는다
            continue
        groups[(name_key(r["track"]), day)].append(i)

    remove, hold, stats = [], [], Counter()
    for (key, day), idxs in groups.items():
        a_idx = [i for i in idxs if rows[i].get("source") == "A"]
        l_idx = [i for i in idxs if (rows[i].get("source") or "L") in BASELINE_SOURCES]
        if not a_idx or not l_idx:
            continue
        sample = rows[idxs[0]]
        if catalog is not None and (catalog.is_noncatalog(sample.get("artist"), sample["track"])
                                    or not catalog.knows(sample.get("artist"), sample["track"])):
            stats["skip_not_catalog_track"] += 1
            continue
        n, s = len(idxs), apple.sessions_for(key, day)
        if n <= s:
            continue
        excess = n - s
        stats["groups_with_excess"] += 1
        stats["excess_plays"] += excess
        a_times = [int(rows[i]["uts"]) for i in a_idx]
        # A 행으로 기록된 세션을 지우고(같은 시각 ±CLAIM 초), 남은 세션마다 가장 가까운 L 을 짝지어 남긴다
        unclaimed = list(apple.session_times(key, day))
        for a in a_times:
            near = [x for x in unclaimed if abs(x - a) <= CLAIM]
            if near:
                unclaimed.remove(min(near, key=lambda x: abs(x - a)))
        pairs = sorted((abs(int(rows[i]["uts"]) - x), i, x) for i in l_idx for x in unclaimed)
        kept_l, used = set(), set()
        for _, i, x in pairs:
            if i not in kept_l and x not in used:
                kept_l.add(i)
                used.add(x)
        cands = []
        for i in l_idx:
            if i in kept_l:
                continue
            t = int(rows[i]["uts"])
            nearest = min(a_times, key=lambda a: abs(a - t))
            info = {"nearest_a_uts": nearest, "gap_to_a_s": abs(nearest - t), "day_ours": n, "day_apple_sessions": s}
            if not apple.active_near(t):
                hold.append((i, {**info, "reason": "hold:no_apple_activity_30min"}))
                continue
            contradicted = apple.playing_other(t, key)
            info["reason"] = "apple_playing_other_song" if contradicted else "near_apple_play"
            cands.append((0 if contradicted else 1, abs(nearest - t), t, i, info))
        cands.sort()
        for _, _, _, i, info in cands[:excess]:
            remove.append((i, info))
            stats[info["reason"]] += 1
        if len(cands) < excess:
            stats["excess_left_unremoved"] += excess - len(cands)
    stats["remove"], stats["hold"] = len(remove), len(hold)
    return remove, hold, stats


def load_apple(apple_dir, alias):
    import build_apple_sessions as bas
    import detect_fake_scrobbles as det
    import fill_apple_gaps as fag
    groups, _ = bas.load_play_end_segments(str(Path(apple_dir) / "Apple Music Play Activity.csv"))
    sessions = fag.build_sessions_all(groups)
    _, _, log_end = det.load_apple_activity(str(Path(apple_dir) / "Apple Music Play Activity.csv"), set())
    catalog = det.load_catalog_index(Path(apple_dir) / "Apple Music Library Tracks.json.zip")
    return AppleSessions(sessions, alias), catalog, log_end


def _read(path):
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


STATE_NAME = "al_double_state.json"


def apple_signature(apple_dir):
    """Apple 내보내기 파일이 바뀌었는지 알아보는 표시 (이름·크기·수정 시각)."""
    out = []
    for name in ("Apple Music Play Activity.csv", "Apple Music Library Tracks.json.zip", "Apple Music Library Tracks.json"):
        f = Path(apple_dir) / name
        if f.exists():
            st = f.stat()
            out.append([name, st.st_size, st.st_mtime_ns])
    return out


def range_hash(rows, log_end_uts):
    """판정 범위(로그가 끝나는 날 전까지의 A·L·B 행)의 지문. 이게 같으면 다시 판정해도 결과가 같다."""
    import hashlib
    end_day = kst_day(log_end_uts) if log_end_uts else ""
    keys = sorted(f"{r['uts']}|{r.get('source') or 'L'}|{name_key(r.get('track') or '')}" for r in rows
                  if str(r.get("uts", "")).strip().isdigit() and ((r.get("source") or "L") == "A" or (r.get("source") or "L") in BASELINE_SOURCES)
                  and kst_day(r["uts"]) < end_day)
    return hashlib.sha1("\n".join(keys).encode("utf-8")).hexdigest()


def up_to_date(data_dir, apple_dir, rows):
    """마지막 정리 뒤로 Apple 내보내기도, 판정 범위의 기록도 바뀌지 않았으면 True (로그를 다시 읽지 않고 알 수 있다)."""
    state = pp.load_json(Path(data_dir) / STATE_NAME, None)
    return bool(state) and state.get("apple_sig") == apple_signature(apple_dir) and \
        state.get("range_hash") == range_hash(rows, state.get("log_end_uts"))


def save_state(data_dir, apple_dir, rows, log_end):
    pp.save_json(Path(data_dir) / STATE_NAME, {"apple_sig": apple_signature(apple_dir), "log_end_uts": log_end,
                                               "range_hash": range_hash(rows, log_end),
                                               "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})


def pending_removals(data_dir, apple_dir, rows):
    """아직 정리하지 않은 이중 기록 수 (ListenBrainz 로 내보내기 전 검사용). Apple 데이터가 없으면 None."""
    if not apple_dir or not (Path(apple_dir) / "Apple Music Play Activity.csv").exists():
        return None
    if up_to_date(data_dir, apple_dir, rows):
        return 0
    apple, catalog, log_end = load_apple(apple_dir, title_aliases(_read(Path(data_dir) / "title_normalize_log.csv")))
    if catalog is None:
        return None
    return len(plan(rows, apple, catalog, log_end)[0])


def main():
    ap = argparse.ArgumentParser(description="A·L 이중 기록 정리 (기본 dry-run)")
    ap.add_argument("--data-dir", default=str(pp.DEFAULT_DATA_DIR))
    ap.add_argument("--apple-dir", default=None, help="Apple Music Activity 폴더 (기본: .env 의 APPLE_ACTIVITY_DIR)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--if-needed", action="store_true",
                    help="앱의 새로고침용: Apple 데이터가 없으면 건너뛰고, 마지막 정리 뒤로 바뀐 것이 없으면 로그를 읽지 않고 끝낸다")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    def skip(reason, message):
        if args.json:
            print(json.dumps({"mode": "apply" if args.apply else "dry-run", "skipped": reason, "removed": 0}, ensure_ascii=False))
        else:
            print(message)

    apple_dir = args.apple_dir or pp.setting("APPLE_ACTIVITY_DIR")
    if not apple_dir or not (Path(apple_dir) / "Apple Music Play Activity.csv").exists():
        if args.if_needed:
            return skip("no_apple_data", "Apple 재생 기록이 설정되지 않아 건너뜁니다.")
        raise SystemExit("Apple Music Play Activity.csv 가 있는 폴더가 필요합니다 (--apple-dir 또는 .env 의 APPLE_ACTIVITY_DIR).")
    data_dir = Path(args.data_dir)
    csv_path = pp.find_data_csv(data_dir)
    if not csv_path:
        raise SystemExit("data 폴더에 *_scrobbles.csv 가 없습니다.")
    header, rows = pp.read_csv(csv_path)
    if args.if_needed and up_to_date(data_dir, apple_dir, rows):
        return skip("up_to_date", "마지막 정리 뒤로 Apple 내보내기와 판정 범위의 기록이 바뀌지 않아 건너뜁니다.")
    apple, catalog, log_end = load_apple(apple_dir, title_aliases(_read(data_dir / "title_normalize_log.csv")))
    if catalog is None:
        if args.if_needed:
            return skip("no_library_json", "Apple 보관함 곡 목록(Library Tracks.json)이 없어 건너뜁니다.")
        raise SystemExit("Apple Music Library Tracks.json(.zip) 이 없어 카탈로그 곡인지 확인할 수 없습니다. 정리를 멈춥니다.")
    remove, hold, stats = plan(rows, apple, catalog, log_end)

    def cand_row(action, i, info):
        r = rows[i]
        return {"action": action, "reason": info["reason"], "uts": r["uts"],
                "kst_time": timeutil.format_uts(r["uts"]),
                "artist": r.get("artist", ""), "album": r.get("album", ""), "track": r["track"], "source": r.get("source", ""),
                "nearest_a_uts": info["nearest_a_uts"], "gap_to_a_s": info["gap_to_a_s"],
                "day_ours": info["day_ours"], "day_apple_sessions": info["day_apple_sessions"]}
    cands = [cand_row("remove", i, x) for i, x in remove] + [cand_row("hold", i, x) for i, x in hold]
    cands.sort(key=lambda c: (c["action"], -int(c["uts"])))
    pp.write_csv_atomic(data_dir / "al_double_candidates.csv", CANDIDATE_FIELDS, cands)

    by_month = Counter(kst_day(rows[i]["uts"])[:7] for i, _ in remove)
    gap_b = Counter("≤2분" if x["gap_to_a_s"] <= 120 else "≤10분" if x["gap_to_a_s"] <= 600 else "≤30분" if x["gap_to_a_s"] <= 1800
                    else "≤2시간" if x["gap_to_a_s"] <= 7200 else ">2시간" for _, x in remove)
    summary = {"mode": "apply" if args.apply else "dry-run", "rows_before": len(rows), "removed": 0, "held": len(hold),
               "candidates": len(remove), "stats": dict(stats), "by_month": dict(sorted(by_month.items())), "gap_to_a": dict(gap_b),
               "apple_log_end_kst": timeutil.format_uts(log_end, "%Y-%m-%d %H:%M") if log_end else None,
               "candidates_file": "al_double_candidates.csv", "backup": None}

    kept = rows
    if args.apply and remove:
        summary["backup"] = make_backup(csv_path, "aldouble").name
        drop = {i for i, _ in remove}
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        kept = [r for i, r in enumerate(rows) if i not in drop]
        pp.write_csv_atomic(csv_path, header, kept)
        log_rows = _read(data_dir / "al_double_log.csv") + [
            {**{k: rows[i].get(k, "") for k in ("uts", "utc_time", "artist", "album", "track", "source")},
             "reason": x["reason"], "nearest_a_uts": x["nearest_a_uts"], "gap_to_a_s": x["gap_to_a_s"], "removed_at": now}
            for i, x in remove]
        pp.write_csv_atomic(data_dir / "al_double_log.csv", LOG_FIELDS, log_rows)
        ledger = _read(data_dir / "preprocess_removed.csv") + [
            {**{k: rows[i].get(k, "") for k in ("uts", "utc_time", "artist", "album", "track", "source")},
             "rule": "apple:al_double", "confidence": "log-count",
             "detail": f"{x['reason']};apple_sessions={x['day_apple_sessions']};ours={x['day_ours']};a_gap={x['gap_to_a_s']}s",
             "removed_at": now} for i, x in remove]
        pp.write_csv_atomic(data_dir / "preprocess_removed.csv", pp.LEDGER_FIELDS, ledger)
        summary["removed"] = len(remove)
        summary["rows_after"] = len(kept)
    if args.apply:
        save_state(data_dir, apple_dir, kept, log_end)      # 다음 새로고침은 바뀐 것이 없으면 로그를 읽지 않고 건너뛴다

    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
        return
    print(f"[{summary['mode']}] {csv_path.name} ({len(rows):,}행), Apple 로그 끝 {summary['apple_log_end_kst']} {timeutil.short()}")
    print(f"  초과가 있는 (곡, 날짜) {stats['groups_with_excess']:,}개, 초과 재생 {stats['excess_plays']:,}")
    print(f"  지울 L/B 행 {stats['remove']:,}개 (Apple 이 다른 곡 재생 중 {stats['apple_playing_other_song']:,} · "
          f"같은 곡 A 근처 {stats['near_apple_play']:,}), 보류 {stats['hold']:,}개, 초과인데 지울 후보가 없던 것 {stats['excess_left_unremoved']:,}")
    print(f"  A 와의 거리: {dict(gap_b)}")
    print(f"  월별: {dict(sorted(by_month.items()))}")
    print(f"  목록: data/al_double_candidates.csv")
    if args.apply:
        print(f"  반영 완료: {len(kept):,}행" + (f" (백업: {summary['backup']}, 기록: al_double_log.csv, preprocess_removed.csv)" if remove else " (지울 것 없음)"))
    else:
        print("  (dry-run: 기록 파일은 수정하지 않았습니다. 반영하려면 --apply)")


if __name__ == "__main__":
    from csv_backup import argv_data_dir, data_lock
    with data_lock(argv_data_dir()):
        main()

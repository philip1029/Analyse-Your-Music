"""전체 정리 파이프라인 회귀 안전망용 하니스: 합성 L+B+A+M 기록과 합성 Apple 로그로 앱의 새로고침이 부르는 순서
(전처리 → 아티스트 통일 → 제목 통일 → A/L 이중 기록 정리)를 임시 폴더에서 그대로 돌리고, 결과를 해시로 모은다.
개인 데이터·.env·config·네트워크는 쓰지 않는다 (data 폴더·Apple 폴더·규칙 파일을 모두 임시 폴더로 지정한다).
tests/test_pipeline_golden.py 가 이 결과를 고정값과 비교한다.
"""

import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HEADER = ["uts", "utc_time", "artist", "album", "track", "source"]
T0 = int(datetime(2026, 4, 10, 0, 0, tzinfo=timezone.utc).timestamp())       # 새로 받은 기록의 시작
HISTORY = T0 - 20 * 86400


def utc(uts):
    return datetime.fromtimestamp(uts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def apple_ts(uts):
    return datetime.fromtimestamp(uts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(uts, artist, album, track, source):
    return [str(uts), utc(uts), artist, album, track, source]


def history_rows():
    """전처리 상태 파일이 처음 만들어질 때 이미 있던 기록 (처리 완료로 본다)."""
    rows = []
    for i in range(12):
        rows.append(row(HISTORY + i * 5000, "Alpha", "Dawn", f"Old Song {i % 4}", "L"))
    for i in range(3):
        rows.append(row(HISTORY + 70000 + i * 900, "Delta", "Dry", "Old Delta", "B"))
    rows.append(row(HISTORY + 90000, "Alpha", "Dawn", "Old Song 0", "A"))
    rows.append(row(HISTORY + 91000, "Echo", "Edge", "Local File", "M"))
    return rows


def new_rows():
    """그 뒤에 받은 기록: 정상 재생, A+L 이중 기록, 반복 스캔(가짜) 의심, L 에만 있는 곡, 표기 차이, 추정(M), 다른 소스(B)."""
    rows = []
    # a. 정상 재생 + 같은 재생이 A 와 L 로 두 번 (L 을 지우고 A 를 남긴다)
    rows.append(row(T0 + 3600, "Alpha", "Dawn", "Dawn Song", "A"))
    rows.append(row(T0 + 3620, "Alpha", "Dawn", "Dawn Song", "L"))
    # b. 곡 길이(200초) 간격으로 6번 반복된 스크로블: Apple 에는 1번만 재생됨
    for k in range(6):
        rows.append(row(T0 + 7200 + k * 200, "Alpha", "Dusk", "Loop Song", "L"))
    # c. Apple 카탈로그에 없는 곡을 L 로 직접 들은 기록 (진짜 기록이니 남는다)
    rows.append(row(T0 + 10000, "Charlie", "Cold", "Live Bootleg", "L"))
    # d. 같은 곡의 표기 차이 (스크로블 표기가 기준)
    rows.append(row(T0 + 12000, "Bravo", "Blue", "Blue Hour", "L"))
    rows.append(row(T0 + 30000, "BRAVO", "blue", "blue hour", "A"))
    # e. 추정(M)과 다른 소스(B)
    rows.append(row(T0 + 40000, "Alpha", "Dusk", "Dusk Song", "M"))
    rows.append(row(T0 + 50000, "Echo", "Edge", "Edge Song", "B"))
    rows.append(row(T0 + 50300, "Echo", "Edge", "Edge Song", "B"))
    # f. 이틀 뒤의 재생 (Apple 로그가 이 날까지 이어져서 앞 날들은 "로그의 마지막 날"이 아니게 된다)
    rows.append(row(T0 + 2 * 86400 + 100, "Echo", "Edge", "Edge Song", "A"))
    return rows


def apple_plays():
    """Apple 재생 로그에 있는 재생: (시작 uts, 곡명, 앨범, 재생 초, 곡 길이 초)."""
    return [
        (T0 + 3600, "Dawn Song", "Dawn", 200, 200),
        (T0 + 7200, "Loop Song", "Dusk", 200, 200),
        (T0 + 30000, "Blue Hour", "Blue", 180, 180),
        (T0 + 50000, "Edge Song", "Edge", 210, 210),
        (T0 + 2 * 86400 + 100, "Edge Song", "Edge", 210, 210),
    ]


def catalog_tracks():
    names = [("Dawn Song", "Alpha", "Dawn"), ("Loop Song", "Alpha", "Dusk"), ("Blue Hour", "Bravo", "Blue"),
             ("Edge Song", "Echo", "Edge"), ("Old Song 0", "Alpha", "Dawn"), ("Dusk Song", "Alpha", "Dusk")]
    return [{"Title": t, "Artist": a, "Album": al, "Apple Music Track Identifier": str(1000 + i)} for i, (t, a, al) in enumerate(names)]


def write_apple(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    cols = ["Event Type", "Song Name", "Album Name", "Container Album Name", "Event Start Timestamp", "Event End Timestamp",
            "Play Duration Milliseconds", "Media Duration In Milliseconds", "Start Position In Milliseconds", "End Position In Milliseconds"]
    with open(folder / "Apple Music Play Activity.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for start, track, album, play_s, media_s in apple_plays():
            end = start + play_s
            w.writerow(["PLAY_START", track, album, album, apple_ts(start), apple_ts(start), "", media_s * 1000, 0, ""])
            w.writerow(["PLAY_END", track, album, album, apple_ts(start), apple_ts(end), play_s * 1000, media_s * 1000, 0, play_s * 1000])
    with zipfile.ZipFile(folder / "Apple Music Library Tracks.json.zip", "w") as z:
        z.writestr("Apple Music Library Tracks.json", json.dumps(catalog_tracks()))


def write_csv(path: Path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)


def append_csv(path: Path, rows):
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(rows)


def run_script(name, args, env):
    out = subprocess.run([sys.executable, str(SCRIPTS / name), *args], env=env, capture_output=True, text=True, timeout=180, cwd=ROOT)
    return out


def last_json(stdout):
    lines = [ln for ln in stdout.splitlines() if ln.startswith("{")]
    return json.loads(lines[-1]) if lines else None


VOLATILE_SUFFIX = ("_at",)                    # removed_at, checked_at 같은 "언제 돌렸나" 열은 해시에서 뺀다


def csv_digest(path: Path) -> str:
    """CSV 내용 해시. 실행 시각이 들어가는 열(…_at)은 뺀다."""
    if not path.exists():
        return "MISSING"
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    keep = [c for c in (rows[0].keys() if rows else []) if not c.endswith(VOLATILE_SUFFIX)]
    text = json.dumps([[r[c] for c in keep] for r in rows], ensure_ascii=False)
    return f"{len(rows)}:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]}"


def strip_volatile(value):
    """요약 JSON 에서 백업 파일 이름·실행 시각처럼 매번 달라지는 값을 뺀다."""
    if isinstance(value, dict):
        return {k: strip_volatile(v) for k, v in value.items() if not (k.endswith(VOLATILE_SUFFIX) or k in ("backup", "backups"))}
    if isinstance(value, list):
        return [strip_volatile(v) for v in value]
    return value


def digest(value) -> str:
    return hashlib.sha256(json.dumps(strip_volatile(value), sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]


def collect(pipeline_txt: str | None = None) -> dict:
    """{항목: 해시 또는 값}. 스크립트 종료 코드·요약 JSON·최종 CSV·변경 기록을 모두 고정한다."""
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        data, apple, cfg = root / "data", root / "apple", root / "config"
        data.mkdir(), cfg.mkdir()
        for name in ("keep.txt", "merge.txt", "title_merge.txt"):
            (cfg / name).write_text("", encoding="utf-8")
        if pipeline_txt is not None:                           # data/rules/pipeline.txt (기준값 바꾸기)
            (cfg / "pipeline.txt").write_text(pipeline_txt, encoding="utf-8")
        csv_path = data / "tester_scrobbles.csv"
        env = {k: v for k, v in os.environ.items() if k not in ("TIMEZONE", "TZ", "PREPROCESS_UNKNOWN_TRACKS", "BACKUP_KEEP", "APPLE_ACTIVITY_DIR")}
        env.update(PYTHONHASHSEED="0", TIMEZONE="Asia/Seoul", DATA_CSV=str(csv_path), AYM_RULES_DIR=str(cfg))   # 규칙 폴더도 임시 폴더 (진짜 data/rules 를 건드리지 않게)

        def steps(with_apple):
            """앱의 새로고침이 부르는 순서. Apple 폴더가 없으면 (처음 쓰는 사람) 로그 규칙·이중 기록 정리는 빠진다."""
            apple_args = ["--apple-dir", str(apple)] if with_apple else []
            out = [
                ("preprocess", "preprocess.py", ["--data-dir", str(data), *apple_args, "--apply", "--json"]),
                ("artists", "normalize_artists.py", ["--data-dir", str(data), "--keep-separate", str(cfg / "keep.txt"), "--manual-merge", str(cfg / "merge.txt"),
                                                     "--canonical-file", str(cfg / "canonical.txt"), "--apply", "--json"]),
                ("titles", "normalize_titles.py", ["--data-dir", str(data), "--manual-merge", str(cfg / "title_merge.txt"), "--apply", "--json"]),
            ]
            if with_apple:
                out.append(("doubles", "dedupe_al_doubles.py", ["--data-dir", str(data), *apple_args, "--apply", "--if-needed", "--json"]))
            return out

        write_csv(csv_path, history_rows())
        for phase in ("history", "new"):
            if phase == "new":
                write_apple(apple)                             # 새 Apple 내보내기가 들어오고
                append_csv(csv_path, new_rows())               # 새로고침이 받아 온 새 기록이 더해진다
            for key, script, args in steps(phase == "new"):
                res = run_script(script, args, env)
                out[f"{phase}:{key}:exit"] = res.returncode
                out[f"{phase}:{key}:json"] = digest(last_json(res.stdout)) if res.returncode == 0 else f"ERR {res.stderr[-300:]}"
            out[f"{phase}:csv"] = csv_digest(csv_path)
            for log in ("preprocess_removed.csv", "artist_normalize_log.csv", "title_normalize_log.csv", "al_double_log.csv", "al_double_candidates.csv"):
                if (data / log).exists():
                    out[f"{phase}:{log}"] = csv_digest(data / log)
        out["_files"] = sorted(p.name for p in data.iterdir() if p.is_file() and ".bak" not in p.name)
        out["_sources_after"] = _sources(csv_path)
        out["_rows_after"] = _rows(csv_path)
    return out


def _sources(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    counts = {}
    for r in rows:
        counts[r["source"]] = counts.get(r["source"], 0) + 1
    return counts


def _rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [[r["uts"], r["artist"], r["album"], r["track"], r["source"]] for r in csv.DictReader(f) if int(r["uts"]) >= T0]


if __name__ == "__main__":
    print(json.dumps(collect(), indent=1, sort_keys=True, ensure_ascii=False))

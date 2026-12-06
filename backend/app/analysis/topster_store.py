"""
저장한 탑스터 (data/topsters.json). favorites.json 처럼 data/ 바로 아래에 두는 사용자 데이터(gitignore 대상)이고,
임시 파일에 쓴 뒤 바꿔치기해서 쓰다가 끊겨도 기존 목록이 깨지지 않는다. 청취 기록 CSV 는 읽지도 쓰지도 않는다.

{"version": 1, "items": [{id, name, created, updated, cols, rows, options, preset, slots}]}
slots 는 칸 순서(왼쪽 위 = 첫째)의 {"artist", "album", "pinned"} 또는 null(빈 칸) 스냅샷이다. 프리셋을 다시 계산한 값이 아니다.
앨범은 이름으로만 저장하고(정규화 키로 지금 기록에서 다시 찾는다: topster.resolve_slots), 그래서 이름 병합 뒤에도 이어진다.
"""

import json
import os
import secrets
import shutil
import tempfile
from pathlib import Path

from app import timeutil
from app.analysis.topster import MAX_COLS, MAX_ROWS

FILE_NAME = "topsters.json"
MAX_SAVED = 100
MAX_NAME = 60
MAX_TITLE = 80

OPTION_DEFAULTS = {
    "names": False, "artist": True, "album": True, "rank": False,
    "bg": "black", "gap": 1.3, "font": 100, "cell": 300,
    "title": "", "show_title": False, "show_user": False, "show_period": False, "show_logo": False,
}
_CHOICES = {"bg": {"black", "white"}, "cell": {200, 300, 400}}
# 칸 간격(gap) = 칸 크기에 대한 %, 글자 크기(font) = 자동 크기에 대한 %. 옛 저장본의 문자열 간격은 아래 값으로 바꿔 읽는다.
_LEGACY_GAP = {"none": 0.0, "tight": 1.3, "normal": 2.6}
GAP_RANGE = (0.0, 10.0)
FONT_RANGE = (50, 150)


def _number(v, lo, hi, default, digits=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    v = min(hi, max(lo, v))
    return round(v, digits) if digits is not None else int(round(v))


def clean_options(raw) -> dict:
    """알려진 키만, 값이 올바르지 않으면 기본값으로."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, default in OPTION_DEFAULTS.items():
        v = raw.get(key, default)
        if key == "gap":
            out[key] = _number(_LEGACY_GAP.get(v, v) if isinstance(v, str) else v, *GAP_RANGE, default, digits=1)
        elif key == "font":
            out[key] = _number(v, *FONT_RANGE, default)
        elif key in _CHOICES:
            out[key] = v if v in _CHOICES[key] and not isinstance(v, bool) else default
        elif key == "title":
            out[key] = v.strip()[:MAX_TITLE] if isinstance(v, str) else default
        else:
            out[key] = bool(v) if isinstance(v, bool) else default
    return out


def clean_slots(raw, count: int) -> list:
    """칸 수(count)에 맞춰 자르거나 빈 칸(null)으로 채운다. 앨범 이름이 없는 칸은 빈 칸."""
    raw = raw if isinstance(raw, list) else []
    out = []
    for slot in raw[:count]:
        album = str(slot.get("album") or "").strip() if isinstance(slot, dict) else ""
        if not album:
            out.append(None)
            continue
        out.append({"artist": str(slot.get("artist") or "").strip(), "album": album, "pinned": bool(slot.get("pinned"))})
    return out + [None] * (count - len(out))


def _clean_preset(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    params = raw.get("params") if isinstance(raw.get("params"), dict) else {}
    return {"id": raw["id"][:20], "params": {str(k)[:20]: v for k, v in params.items() if isinstance(v, (str, int, float, bool)) or v is None}}


def _read(path: Path) -> tuple[list[dict], bool]:
    """(항목들, 읽기 성공 여부). 파일이 없으면 ([], True), 깨졌으면 ([], False)."""
    path = Path(path)
    if not path.exists():
        return [], True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], False
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return [], False
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str) and isinstance(i.get("name"), str)], True


def load(path: Path) -> list[dict]:
    return _read(path)[0]


def _write(path: Path, items: list[dict], readable: bool) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not readable and path.exists():                         # 깨진 파일을 덮어쓰기 전에 한 부 남긴다
        shutil.copy2(path, path.with_name(path.name + ".broken"))
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".topsters-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "items": items}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def upsert(path: Path, raw: dict) -> dict:
    """만들거나(id 없음·모르는 id) 덮어쓴다. 값이 올바르지 않으면 ValueError (아무것도 쓰지 않는다). 저장한 항목을 돌려준다."""
    if not isinstance(raw, dict):
        raise ValueError("탑스터 데이터가 올바르지 않아요.")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("이름을 적어 주세요.")
    if len(name) > MAX_NAME:
        raise ValueError(f"이름은 {MAX_NAME}자 이하로 적어 주세요.")
    try:
        cols, rows = int(raw.get("cols")), int(raw.get("rows"))
    except (TypeError, ValueError):
        raise ValueError("칸 수가 올바르지 않아요.") from None
    if not (1 <= cols <= MAX_COLS and 1 <= rows <= MAX_ROWS):
        raise ValueError(f"칸 수는 1~{MAX_COLS} 사이로 정해 주세요.")

    items, readable = _read(path)
    today = timeutil.today().isoformat()
    old = next((i for i in items if i["id"] == raw.get("id")), None)
    item = {
        "id": old["id"] if old else f"t-{today.replace('-', '')}-{secrets.token_hex(2)}",
        "name": name,
        "created": old.get("created", today) if old else today,
        "updated": today,
        "cols": cols, "rows": rows,
        "options": clean_options(raw.get("options")),
        "preset": _clean_preset(raw.get("preset")),
        "slots": clean_slots(raw.get("slots"), cols * rows),
    }
    if old:
        items = [item if i["id"] == old["id"] else i for i in items]
    else:
        if len(items) >= MAX_SAVED:
            raise ValueError(f"저장한 탑스터는 {MAX_SAVED}개까지예요. 안 쓰는 것을 지워 주세요.")
        items.append(item)
    _write(path, items, readable)
    return item


def delete(path: Path, item_id: str) -> bool:
    items, readable = _read(path)
    kept = [i for i in items if i["id"] != item_id]
    if len(kept) == len(items):
        return False
    _write(path, kept, readable)
    return True

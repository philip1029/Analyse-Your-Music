"""
Apple 입력 파일을 찾고 확인하는 곳 하나 (백엔드와 scripts/ 가 함께 쓴다).

  - 보관함 XML 은 macOS 언어마다 내보내기 이름이 달라서 (전체.xml, Library.xml, ライブラリ.xml 등) 이름을 하나로 못 박으면 영어·일본어 사용자는
    곡 길이·로컬 재생·아티스트 보강이 조용히 빠진다. 그래서 ① 알려진 이름 → ② 그래도 없으면 폴더 안 .xml 중 보관함 목록(plist 의 Tracks)이
    든 파일을 찾는다 (여럿이면 가장 큰 파일: 플레이리스트 내보내기도 Tracks 가 있지만 보관함 전체가 더 크다. 결정적).
  - 재생 로그(Apple Music Play Activity.csv)에 필요한 열이 없으면 `row.get()` 이 None 이라 0건이 조용히 만들어진다. 그래서 읽기 전에 열을 확인하고,
    없으면 어떤 열이 없는지 알려 주며 멈춘다 (require_columns).

표준 라이브러리만 쓴다.
"""

import csv
from pathlib import Path

LIBRARY_XML_NAMES = [
    "전체.xml", "라이브러리.xml",                                      # 한국어 macOS (전체.xml 은 사용자가 정한 이름)
    "Library.xml", "Music Library.xml", "iTunes Music Library.xml", "iTunes Library.xml",   # 영어, 옛 iTunes
    "ライブラリ.xml", "音乐库.xml", "資料庫.xml", "Bibliothek.xml", "Bibliothèque.xml", "Biblioteca.xml",     # 일본어·중국어·유럽어 이름 일부
]
PLAYLIST_XML_NAMES = ["플레이리스트.xml", "Playlists.xml", "Playlist.xml", "プレイリスト.xml"]
PLAY_ACTIVITY_NAME = "Apple Music Play Activity.csv"

# 앱이 재생 로그에서 읽는 열 (가짜/중복 판정·곡 길이)
PLAY_ACTIVITY_REQUIRED = ("Event Type", "Event Start Timestamp", "Song Name", "Play Duration Milliseconds", "Media Duration In Milliseconds")
# 재생 세션을 다시 만드는 스크립트(build_apple_sessions, fill_apple_gaps)가 더 읽는 열
SESSION_REQUIRED = PLAY_ACTIVITY_REQUIRED + ("Event End Timestamp", "Start Position In Milliseconds", "End Position In Milliseconds",
                                             "Album Name", "Container Album Name")

LIBRARY_XML_HELP = ("음악 앱(맥) → 파일 → 라이브러리 → ‘라이브러리 내보내기…’ 로 만든 .xml 파일을 Apple 폴더에 넣으세요. "
                    "파일 이름은 달라도 돼요 (폴더 안의 .xml 중 보관함 목록이 든 파일을 찾아요).")

_SNIFF_BYTES = 262_144


def _looks_like_library(path: Path) -> bool:
    """겉모양으로 보관함 목록 plist 인지 (<plist> 이고 앞쪽에 Tracks 키). 큰 파일을 통째로 읽지 않는다."""
    try:
        with open(path, "rb") as f:
            head = f.read(_SNIFF_BYTES)
    except OSError:
        return False
    return b"<plist" in head and b"<key>Tracks</key>" in head


def _by_name(folder: Path, names: list[str]) -> Path | None:
    for name in names:
        if (folder / name).is_file():
            return folder / name
    lowered = {n.lower(): n for n in names}                 # 대소문자만 다른 이름(맥 기본 설정 등)
    try:
        for p in sorted(folder.iterdir()):
            if p.is_file() and p.name.lower() in lowered:
                return p
    except OSError:
        pass
    return None


def find_library_xml(folder) -> Path | None:
    """folder 안의 보관함 XML. 알려진 이름 → 없으면 .xml 중 Tracks 가 든 파일(가장 큰 것). 없으면 None."""
    base = Path(folder) if folder else None
    if not base or not base.is_dir():
        return None
    named = _by_name(base, LIBRARY_XML_NAMES)
    if named is not None:
        return named
    try:
        found = [p for p in base.iterdir() if p.is_file() and p.suffix.lower() == ".xml" and _looks_like_library(p)]
    except OSError:
        return None
    if not found:
        return None
    return sorted(found, key=lambda p: (-p.stat().st_size, p.name))[0]


def find_playlist_xml(folder) -> Path | None:
    base = Path(folder) if folder else None
    return _by_name(base, PLAYLIST_XML_NAMES) if base and base.is_dir() else None


def missing_columns(csv_path, required) -> list[str]:
    """csv_path 의 머리글에 없는 필수 열 이름 (파일이 없거나 읽지 못하면 모두 없는 것으로 본다)."""
    try:
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            header = next(csv.reader(f), [])
    except OSError:
        return list(required)
    present = {h.strip() for h in header}
    return [c for c in required if c not in present]


def require_columns(csv_path, required, label: str = PLAY_ACTIVITY_NAME) -> None:
    """필수 열이 없으면 어떤 열이 없는지 알려 주고 멈춘다 (SystemExit). 조용히 0건을 만들지 않는다."""
    missing = missing_columns(csv_path, required)
    if missing:
        raise SystemExit(f"{label} 에 필요한 열이 없어요: {', '.join(missing)} (파일: {csv_path}). "
                         "privacy.apple.com 에서 받은 ‘Apple Music 활동’ 파일이 맞는지, 열 이름이 바뀐 새 형식은 아닌지 확인해 주세요.")

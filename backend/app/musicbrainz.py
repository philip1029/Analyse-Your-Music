"""
MusicBrainz / Cover Art Archive 조회 (API 키가 필요 없는 공개 서비스). Last.fm API 가 2026-12-01부터 Pro 전용이 되어,
곡 길이·앨범 커버·장르 태그를 Last.fm 없이 채우는 대체 경로로 쓴다.

  - MusicBrainz 는 "평균 초당 1회"까지만 허용한다. 이 모듈의 모든 요청은 프로세스 안에서 하나의 잠금과 간격(GAP)을 공유한다
    (서버가 여러 요청을 동시에 처리해도 MusicBrainz 에는 순서대로 간다).
  - 503(요청 한도)·네트워크 오류는 잠깐 쉬었다 다시 시도하고, 그래도 안 되면 "error"(일시적) — 호출하는 쪽은 캐시하지 않는다.
  - 판정은 규칙 기반: 제목이 정규화해서 같고 아티스트가 같거나 서로 포함될 때만 그 결과를 쓴다 (비슷한 다른 곡을 고르지 않는다).
"""

import threading
import time
import unicodedata
import re
from collections import Counter

import requests

API = "https://musicbrainz.org/ws/2/"
CAA = "https://coverartarchive.org/"
USER_AGENT = "AnalyseYourMusic/0.2 (personal listening dashboard; https://github.com/philip1029/Analyse-Your-Music)"
GAP = 1.1
TIMEOUT = 20

_lock = threading.Lock()
_last = [0.0]


def norm(s) -> str:
    """비교용: NFKC, 소문자, 라틴 악센트 제거(é→e, ü→u), 글자·숫자만. 가나의 탁점(が)·한글은 그대로 둔다."""
    text = unicodedata.normalize("NFKC", str(s or "")).lower()
    folded = "".join(ch for ch in unicodedata.normalize("NFD", text)
                     if not (unicodedata.combining(ch) and ord(ch) < 0x0370))     # 라틴 결합 부호만 뗀다
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFC", folded))


def phrase(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def artist_matches(want, got) -> bool:
    a, b = norm(want), norm(got)
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a))


def credit_names(credits) -> list[str]:
    """artist-credit 목록 → 비교할 이름들 (전체 크레딧 문자열 + 각 아티스트 이름 + 크레딧 표기)."""
    names = ["".join(c.get("name", "") + c.get("joinphrase", "") for c in credits or [])]
    for c in credits or []:
        names += [c.get("name", ""), (c.get("artist") or {}).get("name", "")]
    return list(dict.fromkeys(n for n in names if n))


class MusicBrainz:
    """요청 간격을 프로세스 전체에서 지키는 작은 클라이언트. get 은 (상태, JSON): ok / notfound / error."""

    def __init__(self, session=None, gap=GAP, sleep=time.sleep, now=time.monotonic):
        self.session = session or requests.Session()
        self.gap, self.sleep, self.now = gap, sleep, now
        self.calls = 0

    def _wait_turn(self):
        with _lock:
            wait = _last[0] + self.gap - self.now()
            if wait > 0:
                self.sleep(wait)
            _last[0] = self.now()

    def get(self, path, params):
        for retry_wait in (0, 2.5, 5, 8):
            if retry_wait:
                self.sleep(retry_wait)
            self._wait_turn()
            self.calls += 1
            try:
                r = self.session.get(API + path, params={**params, "fmt": "json"}, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
            except requests.RequestException:
                continue
            if r.status_code == 200:
                try:
                    return "ok", r.json()
                except ValueError:
                    continue
            if r.status_code in (400, 404):
                return "notfound", None
            # 503(요청 한도)·5xx: 다시 시도
        return "error", None

    # ------------------------------------------------------------------ 곡 길이

    def recording_length(self, artist, title):
        """(상태, 초 또는 None). 제목이 같고 아티스트가 맞는 녹음들의 길이 중 가장 많이 나온 값 (±2초는 같은 값으로 본다)."""
        st, data = self.get("recording/", {"query": f"recording:{phrase(title)} AND artist:{phrase(artist)}", "limit": 25})
        if st != "ok":
            return st, None
        lengths = []
        for rec in data.get("recordings", []):
            if norm(rec.get("title")) != norm(title) or not rec.get("length"):
                continue
            if not any(artist_matches(artist, n) for n in credit_names(rec.get("artist-credit"))):
                continue
            lengths.append(round(rec["length"] / 1000))
        return "ok", pick_length(lengths)

    # ------------------------------------------------------------------ 앨범 커버

    def release_groups(self, artist, album):
        """(상태, [release-group id]) 제목이 같고 아티스트가 맞는 것만, 검색 점수 순.
        아티스트는 표기(artist)와 대표 이름(artistname) 둘 다로 찾고, "A/B" 처럼 기호로 이어진 제목은 통째로 안 걸리는 일이 있어 한 부분으로도 찾는다."""
        ids = []
        parts = [p.strip() for p in re.split(r"[^\w\s]+", str(album)) if p.strip()]
        queries = [album] + (sorted((p for p in parts if len(p) >= 3), key=lambda p: (-len(p), p))[:2] if len(parts) > 1 else [])
        for title in queries:
            st, data = self.get("release-group/", {"query": f"releasegroup:{phrase(title)} AND (artist:{phrase(artist)} OR artistname:{phrase(artist)})", "limit": 10})
            if st != "ok":
                return st, []
            ids = [rg["id"] for rg in data.get("release-groups", [])
                   if norm(rg.get("title")) == norm(album) and any(artist_matches(artist, n) for n in credit_names(rg.get("artist-credit")))]
            if ids:
                break
        return "ok", ids

    def release_group_hits(self, album, artist=None, limit=25):
        """(상태, [{"title", "artist", "credits", "canon", "year"}]) 검색 점수 순. credits = 릴리스에 표기된 이름들, canon = MusicBrainz 의 대표 아티스트 이름들. artist 를 주면 그 아티스트로 좁히고 (artist = 릴리스에 표기된 이름, artistname = MusicBrainz 의 대표 이름: 혁오 의 앨범은 HYUKOH 로 표기돼 있어 표기만으로는 안 걸린다), 없으면 제목만으로 찾는다.
        제목이 같은지·아티스트가 맞는지는 판단하지 않는다 (부르는 쪽이 규칙으로 고른다)."""
        query = f"releasegroup:{phrase(album)}" + (f" AND (artist:{phrase(artist)} OR artistname:{phrase(artist)})" if artist else "")
        st, data = self.get("release-group/", {"query": query, "limit": limit})
        if st == "notfound":
            return "ok", []                                  # 검색어를 못 쓰는 경우: 일시적 오류가 아니라 "없음"
        if st != "ok":
            return st, []
        hits = []
        for rg in data.get("release-groups", []):
            credits = credit_names(rg.get("artist-credit"))
            canon = [(c.get("artist") or {}).get("name", "") for c in rg.get("artist-credit") or [] if (c.get("artist") or {}).get("name")]
            hits.append({"title": rg.get("title", ""), "artist": credits[0] if credits else "", "credits": credits, "canon": canon,
                         "year": (rg.get("first-release-date") or "")[:4] or None})
        return "ok", hits

    def artist_official_name(self, artist):
        """(상태, MusicBrainz 의 대표 이름 또는 None). 이름이나 별칭이 artist 와 같은 아티스트가 딱 하나일 때만 (예: 빈지노 → Beenzino).
        이미 같은 이름이거나, 후보가 둘 이상이거나, 없으면 None (추측하지 않는다)."""
        st, data = self.get("artist/", {"query": f"artist:{phrase(artist)} OR alias:{phrase(artist)}", "limit": 5})
        if st == "notfound":
            return "ok", None
        if st != "ok":
            return st, None
        want = norm(artist)
        names = {a.get("name", "") for a in data.get("artists", []) if int(a.get("score", 0)) >= 90 and a.get("name")
                 and (norm(a["name"]) == want or any(norm(x.get("name")) == want for x in a.get("aliases", []) or []))}
        if len(names) != 1:
            return "ok", None
        name = names.pop()
        return "ok", (None if norm(name) == want else name)

    def cover_url(self, artist, album, size=500):
        """(상태, Cover Art Archive 앞면 이미지 주소 또는 None)."""
        st, ids = self.release_groups(artist, album)
        if st != "ok":
            return st, None
        for rg_id in ids[:3]:
            url = f"{CAA}release-group/{rg_id}/front-{size}"
            try:
                r = self.session.head(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, allow_redirects=False)
            except requests.RequestException:
                return "error", None
            if r.status_code in (200, 307, 302):
                return "ok", url
            if r.status_code >= 500:
                return "error", None
        return "ok", None

    def release_group_info(self, mbid):
        """(상태, {"title", "artist", "type", "year"} 또는 None). 이름 검색 없이 release-group ID 로 직접 조회한다 (앨범 직접 지정이 쓴다).
        상태: ok / notfound(그런 ID 없음) / error(일시적). year 는 최초 발매일의 연도(모르면 None)."""
        st, data = self.get(f"release-group/{mbid}", {"inc": "artist-credits"})
        if st != "ok":
            return st, None
        credits = data.get("artist-credit") or []
        artist = "".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in credits).strip()
        year = (data.get("first-release-date") or "")[:4]
        return "ok", {"title": data.get("title", ""), "artist": artist, "type": data.get("primary-type"),
                      "year": int(year) if year.isdigit() else None}

    def cover_url_for_id(self, mbid, size=500):
        """(상태, Cover Art Archive 앞면 이미지 주소 또는 None) — release-group ID 로 바로 (cover_url 과 달리 이름 검색을 건너뛴다)."""
        url = f"{CAA}release-group/{mbid}/front-{size}"
        try:
            r = self.session.head(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException:
            return "error", None
        if r.status_code in (200, 307, 302):
            return "ok", url
        return ("error", None) if r.status_code >= 500 else ("ok", None)

    # ------------------------------------------------------------------ 장르 태그

    def artist_tags(self, artist):
        """(상태, [{"name", "count"}]) count 는 0~100 (가장 많이 붙은 태그 = 100). 장르(genres)가 있으면 그것을, 없으면 태그를 쓴다."""
        st, data = self.get("artist/", {"query": f"artist:{phrase(artist)}", "limit": 5})
        if st != "ok":
            return st, []
        hit = next((a for a in data.get("artists", [])
                    if int(a.get("score", 0)) >= 90 and (norm(a.get("name")) == norm(artist)
                                                         or any(norm(x.get("name")) == norm(artist) for x in a.get("aliases", []) or []))), None)
        if hit is None:
            return "ok", []
        st, info = self.get(f"artist/{hit['id']}", {"inc": "genres+tags"})
        if st != "ok":
            return st, []
        return "ok", scale_tags(info.get("genres") or info.get("tags") or [])


def pick_length(lengths):
    """가장 많이 나온 길이 (±2초 묶음). 동률이면 짧은 쪽. 없으면 None."""
    if not lengths:
        return None
    votes = Counter()
    for x in lengths:
        votes[x] = sum(1 for y in lengths if abs(x - y) <= 2)
    return sorted(votes, key=lambda x: (-votes[x], x))[0]


def scale_tags(tags, limit=20):
    """MusicBrainz 태그(투표 수) → Last.fm 과 같은 0~100 척도 [{"name", "count"}] (많은 순)."""
    tags = [t for t in tags if t.get("name") and int(t.get("count", 0)) > 0]
    if not tags:
        return []
    top = max(int(t["count"]) for t in tags)
    out = [{"name": t["name"].lower(), "count": max(1, round(int(t["count"]) * 100 / top))} for t in tags]
    out.sort(key=lambda t: (-t["count"], t["name"]))
    return out[:limit]

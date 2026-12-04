import { useCallback, useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { LINE } from "./RankRow";
import { CAT, MUTED } from "./theme";

// MusicBrainz 에 등록된 이름과 다르게 적힌 앨범을 모아서, 등록된 이름으로 바꾸는 화면 (Library 의 "앨범 이름 맞추기").
// 이름을 바꾸는 일은 앨범 제목 병합과 같은 규칙(data/rules/title_merge.txt)으로 남아서, 새로고침 때도 적용되고 병합 화면에서 되돌릴 수 있다.

type State = "unregistered" | "renamed_missing" | "unchecked" | "ignored" | "registered";
type Candidate = { title: string; artist: string; year: string | null; same_artist: boolean };
type Item = { artist: string; album: string; plays: number; state: State; candidates: Candidate[]; mb_artist: string | null; mb_title: string | null; checked: string | null; renamed_from: string | null };
type Counts = Record<State, number>;
type Page = { error?: string; total: number; counts: Counts; items: Item[]; running: boolean };

const PAGE = 30;
const POLL_MS = 5000;
const FILTERS: { id: State; label: string }[] = [
  { id: "unregistered", label: "등록 안 된 이름" },
  { id: "renamed_missing", label: "바꿨는데도 못 찾음" },
  { id: "unchecked", label: "아직 확인 안 함" },
  { id: "ignored", label: "그대로 둔 것" },
  { id: "registered", label: "등록됨" },
];
const mbSearch = (item: Item) => `https://musicbrainz.org/search?type=release_group&method=indexed&query=${encodeURIComponent(`${item.album} ${item.artist}`)}`;

const smallBtn = (enabled: boolean, primary = true) => ({
  padding: "0.2rem 0.7rem",
  borderRadius: 999,
  border: LINE,
  background: enabled && primary ? CAT.album.main : "transparent",
  color: enabled && primary ? "#1a1b1e" : MUTED,
  fontWeight: 700,
  fontSize: "0.8rem",
  cursor: enabled ? "pointer" : "default",
});

type ArtistPending = { to: string; rows: number; joins: boolean };

function Row({ item, onRenamed, onChanged, onArtistRenamed }: {
  item: Item;
  onRenamed: (item: Item, to: string, rows: number, backup: string | null) => void;
  onChanged: (next: Item) => void;
  onArtistRenamed: (item: Item, to: string, rows: number, backup: string | null, joined: boolean) => void;
}) {
  const [pending, setPending] = useState<string | null>(null);        // 확인을 기다리는 새 이름
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const post = (path: string, body: object) =>
    fetch(`${BASE_URL}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());

  const rename = (to: string) => {
    setBusy(true);
    setError(null);
    post("/api/title-merge", { kind: "album", artist: item.artist, variant: item.album, canonical: to, allow_new: true })
      .then((d) => {
        if (d.error) return setError(d.error);
        // 바꾼 이름이 정말 등록돼 있는지 바로 확인한다 (다른 확인이 돌고 있으면 실패하지만, 그 확인이 곧 이 앨범도 다룬다)
        return post("/api/album-registry/item", { artist: item.artist, album: to })
          .catch(() => null)
          .finally(() => onRenamed(item, to, d.applied_rows ?? 0, d.backup ?? null));
      })
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  };

  const update = (body: object) => {
    setBusy(true);
    setError(null);
    post("/api/album-registry/item", { artist: item.artist, album: item.album, ...body })
      .then((d) => (d.error ? setError(d.error) : onChanged({ ...item, state: d.state, candidates: d.candidates ?? [], mb_artist: d.mb_artist ?? null, mb_title: d.mb_title ?? null })))
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  };

  // 아티스트 이름 바꾸기: 앨범이 아니라 이 아티스트의 모든 기록(다른 앨범 포함)의 이름이 바뀐다. 기존 아티스트 병합의 "이름 바꾸기"와 같은 규칙을 쓴다.
  const [artistOpen, setArtistOpen] = useState(false);
  const [newArtist, setNewArtist] = useState(item.mb_artist ?? "");
  const [artistPending, setArtistPending] = useState<ArtistPending | null>(null);
  const askArtist = () => {
    setBusy(true);
    setError(null);
    fetch(`${BASE_URL}/api/artist-merge/preview?variant=${encodeURIComponent(item.artist)}&canonical=${encodeURIComponent(newArtist.trim())}&rename=true`)
      .then((r) => r.json())
      .then((d) => (d.error ? setError(d.error) : setArtistPending({ to: newArtist.trim(), rows: d.variant.total, joins: !d.rename })))
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  };
  const renameArtist = (p: ArtistPending) => {
    setBusy(true);
    setError(null);
    post("/api/artist-merge", { variant: item.artist, canonical: p.to, rename: true })
      .then((d) => (d.error ? setError(d.error) : onArtistRenamed(item, p.to, d.applied_rows ?? 0, d.backup ?? null, !d.rename)))
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  };
  const artistOk = newArtist.trim() !== "" && newArtist.trim() !== item.artist;

  const typed = text.trim();
  const typedOk = typed !== "" && typed !== item.album;
  return (
    <li style={{ padding: "0.6rem 0.2rem", borderBottom: LINE, listStyle: "none" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: "0.7rem", flexWrap: "wrap" }}>
        <div style={{ flex: 1, minWidth: 200 }}>
          <div style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{item.album}</div>
          <div style={{ color: MUTED, fontSize: "0.82rem", overflowWrap: "anywhere" }}>{item.artist} · {item.plays.toLocaleString()}회</div>
          {item.state === "registered" && item.mb_title && (
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: "0.82rem", marginTop: 2 }}>
              <span style={{ overflowWrap: "anywhere" }}>MusicBrainz 표기는 ‘{item.mb_title}’ 이에요 (글자만 달라서 등록됨으로 봐요).</span>
              <button type="button" disabled={busy} onClick={() => setPending(item.mb_title)} style={smallBtn(!busy)}>이 표기로 바꾸기</button>
            </div>
          )}
          {item.mb_artist && (
            <div style={{ color: MUTED, fontSize: "0.8rem", overflowWrap: "anywhere" }}>
              MusicBrainz 에는 아티스트가 ‘{item.mb_artist}’ 로 등록돼 있어요{item.state === "registered" ? " (앨범 이름은 같아서 바꿀 게 없어요)" : ""}.
            </div>
          )}
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {item.state === "ignored" ? (
            <button type="button" disabled={busy} onClick={() => update({ ignored: false })} style={smallBtn(!busy, false)}>숨김 해제</button>
          ) : (
            <>
              {(item.state === "unregistered" || item.state === "renamed_missing") && <button type="button" disabled={busy} onClick={() => update({ ignored: true })} style={smallBtn(!busy, false)} title="이 이름이 맞으니 목록에서 뺍니다">그대로 두기</button>}
              {item.state !== "unchecked" && <button type="button" disabled={busy} onClick={() => update({})} style={smallBtn(!busy, false)} title="MusicBrainz 에서 다시 확인합니다">다시 확인</button>}
            </>
          )}
        </div>
      </div>

      {(item.state === "unregistered" || item.state === "renamed_missing") && (
        <div style={{ marginTop: "0.4rem" }}>
          {item.renamed_from && (
            <div style={{ color: MUTED, fontSize: "0.82rem", marginBottom: 4 }}>
              ‘{item.renamed_from}’ 에서 바꿨는데 MusicBrainz 에서 이 이름을 찾지 못했어요. 다른 이름을 적거나, 그대로 둘 거면 ‘그대로 두기’를 누르세요.
              커버는 ‘커버 누락’, 발매연도는 Music by decade 의 연도 편집에서 직접 지정할 수 있어요. 잘못 바꿨다면 병합 → 앨범에서 되돌려요.
            </div>
          )}
          {item.candidates.length === 0 ? (
            <div style={{ color: MUTED, fontSize: "0.82rem" }}>비슷한 등록 이름을 못 찾았어요. 아래에 직접 적거나 ‘그대로 두기’를 누르세요.</div>
          ) : (
            <ul style={{ margin: 0, padding: 0 }}>
              {item.candidates.map((c) => (
                <li key={`${c.title}\t${c.artist}`} style={{ listStyle: "none", display: "flex", gap: "0.6rem", alignItems: "center", flexWrap: "wrap", padding: "0.15rem 0" }}>
                  <span style={{ flex: 1, minWidth: 180, overflowWrap: "anywhere" }}>
                    → <strong>{c.title}</strong>
                    <span style={{ color: MUTED, fontSize: "0.82rem" }}> · {c.artist}{c.year ? ` · ${c.year}` : ""}{c.same_artist ? "" : " (아티스트가 달라요)"}</span>
                  </span>
                  <button type="button" disabled={busy} onClick={() => setPending(c.title)} style={smallBtn(!busy)}>이 이름으로</button>
                </li>
              ))}
            </ul>
          )}
          <div style={{ display: "flex", gap: 6, marginTop: 6, flexWrap: "wrap", alignItems: "center" }}>
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && typedOk && !busy && setPending(typed)}
              placeholder="새 앨범 이름 (아티스트가 아니라 앨범 제목)"
              aria-label={`${item.album} 새 이름`}
              style={{ flex: 1, minWidth: 200, padding: "0.25rem 0.5rem", borderRadius: 6, border: LINE, background: "transparent", color: "inherit" }}
            />
            <button type="button" disabled={!typedOk || busy} onClick={() => setPending(typed)} style={smallBtn(typedOk && !busy)}>바꾸기</button>
            <a href={mbSearch(item)} target="_blank" rel="noopener noreferrer" style={{ color: MUTED, fontSize: "0.8rem" }}>MusicBrainz에서 찾기 ↗</a>
          </div>
        </div>
      )}

      <div style={{ marginTop: "0.4rem" }}>
        {!artistOpen ? (
          <button type="button" onClick={() => setArtistOpen(true)} style={smallBtn(true, false)} title="이 아티스트의 모든 기록의 아티스트 이름을 바꿉니다">아티스트 이름 바꾸기</button>
        ) : (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <input
              value={newArtist}
              onChange={(e) => { setNewArtist(e.target.value); setArtistPending(null); }}
              onKeyDown={(e) => e.key === "Enter" && artistOk && !busy && askArtist()}
              placeholder={item.mb_artist ? `새 아티스트 이름 (MusicBrainz: ${item.mb_artist})` : "새 아티스트 이름 (예: ミドリ)"}
              aria-label={`${item.artist} 새 아티스트 이름`}
              style={{ flex: 1, minWidth: 200, padding: "0.25rem 0.5rem", borderRadius: 6, border: LINE, background: "transparent", color: "inherit" }}
            />
            <button type="button" disabled={!artistOk || busy} onClick={askArtist} style={smallBtn(artistOk && !busy)}>바꾸기</button>
            <button type="button" onClick={() => { setArtistOpen(false); setArtistPending(null); }} style={smallBtn(true, false)}>닫기</button>
          </div>
        )}
      </div>
      {artistPending && (
        <div style={{ marginTop: "0.5rem", padding: "0.5rem 0.7rem", border: LINE, borderRadius: 8, fontSize: "0.88rem" }}>
          <div style={{ overflowWrap: "anywhere" }}>
            아티스트 ‘{item.artist}’ → ‘<strong>{artistPending.to}</strong>’ 로 바꿉니다. 이 앨범만이 아니라 이 아티스트의 <strong>모든 기록({artistPending.rows.toLocaleString()}행)</strong>이 바뀌고, 바꾸기 전 백업이 남아요.
            {artistPending.joins ? " 이미 기록에 있는 이름이라 두 아티스트가 하나로 합쳐져요." : ""} 앞으로 가져오는 기록도 같은 이름으로 바뀌고, 병합 → 아티스트에서 되돌릴 수 있어요.
          </div>
          <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
            <button type="button" disabled={busy} onClick={() => renameArtist(artistPending)} style={smallBtn(!busy)}>{busy ? "바꾸는 중…" : "바꾸기"}</button>
            <button type="button" disabled={busy} onClick={() => setArtistPending(null)} style={smallBtn(!busy, false)}>취소</button>
          </div>
        </div>
      )}

      {pending !== null && (
        <div style={{ marginTop: "0.5rem", padding: "0.5rem 0.7rem", border: LINE, borderRadius: 8, fontSize: "0.88rem" }}>
          <div style={{ overflowWrap: "anywhere" }}>
            ‘{item.album}’ → ‘<strong>{pending}</strong>’ 로 바꿉니다. 이 앨범의 기록(약 {item.plays.toLocaleString()}행)이 바뀌고, 바꾸기 전 백업이 남아요.
            앞으로 새로 가져오는 기록도 같은 이름으로 바뀝니다 (되돌리기: 병합 → 앨범).
          </div>
          <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
            <button type="button" disabled={busy} onClick={() => rename(pending)} style={smallBtn(!busy)}>{busy ? "바꾸는 중…" : "바꾸기"}</button>
            <button type="button" disabled={busy} onClick={() => setPending(null)} style={smallBtn(!busy, false)}>취소</button>
          </div>
        </div>
      )}
      {error && <div style={{ color: "#e07070", fontSize: "0.82rem", marginTop: "0.25rem" }}>{error}</div>}
    </li>
  );
}


type PlanArtist = { artist: string; to: string; albums: number; rows: number; joins: boolean; linked: boolean };
type PlanMapped = { artist: string; to: string; rows: number };
type PlanAmbiguous = { artist: string; options: string[]; rows: number };
type PlanAlbum = { artist: string; album: string; to: string; year: string | null; safe: boolean };
type Plan = { error?: string; artists: PlanArtist[]; ambiguous: PlanAmbiguous[]; mapped: PlanMapped[]; albums: PlanAlbum[] };
type BulkResult = { error?: string; artists: number; albums: number; artist_rows: number; album_rows: number; backups: string[]; skipped: { what: string; reason: string }[] };
const albumKey = (a: PlanAlbum) => `${a.artist}\t${a.album}`;

// MusicBrainz 기준으로 한꺼번에 바꾸기: 계산만 먼저 보여 주고, 체크한 것만 바꾼다 (아티스트 → 앨범 순서, 백업은 각각 한 번).
function BulkPanel({ onDone }: { onDone: (r: BulkResult) => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [artists, setArtists] = useState<Set<string>>(new Set());
  const [albums, setAlbums] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    fetch(`${BASE_URL}/api/album-registry/bulk-plan`)
      .then((r) => r.json())
      .then((d: Plan) => {
        if (d.error) return setError(d.error);
        setPlan(d);
        setArtists(new Set(d.artists.filter((a) => !a.joins && !a.linked).map((a) => a.artist)));   // 이름만 바뀌는 것은 선택해 두고, 다른 이름과 합쳐지거나 공동 크레딧으로 묶여 세는 것은 직접 고르게 한다
        setAlbums(new Set(d.albums.filter((a) => a.safe).map(albumKey)));  // 앨범은 The/EP 차이뿐인 것만 선택해 둔다
      })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const toggle = (set: Set<string>, key: string, put: (s: Set<string>) => void) => {
    const next = new Set(set);
    if (!next.delete(key)) next.add(key);
    put(next);
    setConfirm(false);
  };
  const apply = () => {
    if (!plan) return;
    setBusy(true);
    setError(null);
    fetch(`${BASE_URL}/api/album-registry/bulk`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        artists: plan.artists.filter((a) => artists.has(a.artist)).map((a) => ({ artist: a.artist, to: a.to })),
        albums: plan.albums.filter((a) => albums.has(albumKey(a))).map((a) => ({ artist: a.artist, album: a.album, to: a.to })),
      }),
    })
      .then((r) => r.json())
      .then((d: BulkResult) => {
        if (d.error) return setError(d.error);
        setConfirm(false);
        onDone(d);
        load();
      })
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  };

  if (error && !plan) return <p style={{ color: "#e07070" }}>{error}</p>;
  if (!plan) return <p style={{ color: MUTED }}>계산하는 중…</p>;
  const pickedArtists = plan.artists.filter((a) => artists.has(a.artist));
  const nA = pickedArtists.length;
  const nB = plan.albums.filter((a) => albums.has(albumKey(a))).length;
  const rowsA = pickedArtists.reduce((n, a) => n + a.rows, 0);
  const section = { margin: "0.8rem 0 0.3rem", fontWeight: 700 } as const;
  const line = { display: "flex", gap: "0.5rem", alignItems: "baseline", padding: "0.2rem 0", borderBottom: LINE, overflowWrap: "anywhere" } as const;
  return (
    <div style={{ border: LINE, borderRadius: 8, padding: "0.8rem 1rem", margin: "0.6rem 0" }}>
      <p style={{ color: MUTED, fontSize: "0.85rem", margin: 0 }}>
        MusicBrainz 에 등록된 이름 기준으로 바뀔 것을 미리 계산했어요. 아직 아무것도 바뀌지 않았고, 체크한 것만 바뀝니다. 아티스트를 먼저 바꾸고 앨범을 바꾸며, 각각 백업이 한 번씩 남아요.
      </p>

      <div style={section}>아티스트 이름 ({plan.artists.length}명)</div>
      <div style={{ color: MUTED, fontSize: "0.8rem", marginBottom: 4 }}>‘합쳐져요’는 이미 기록에 있는 다른 아티스트와 하나가 돼요 (예: Kanye West → Ye). ‘공동 크레딧’은 A & B 같은 표기라 앱이 다른 표기와 묶어 세는 이름이에요. 둘 다 영향이 커서 미리 선택하지 않았어요 (되돌릴 수 있어요).</div>
      <div style={{ display: "flex", gap: 6, margin: "0 0 4px" }}>
        <button type="button" style={smallBtn(true, false)} onClick={() => { setArtists(new Set(plan.artists.map((a) => a.artist))); setConfirm(false); }}>모두 선택</button>
        <button type="button" style={smallBtn(true, false)} onClick={() => { setArtists(new Set()); setConfirm(false); }}>모두 해제</button>
      </div>
      <div style={{ maxHeight: 320, overflowY: "auto" }}>
        {plan.artists.map((a) => (
          <label key={a.artist} style={line}>
            <input type="checkbox" checked={artists.has(a.artist)} onChange={() => toggle(artists, a.artist, setArtists)} />
            <span style={{ flex: 1 }}>
              {a.artist} → <strong>{a.to}</strong>
              <span style={{ color: MUTED, fontSize: "0.8rem" }}> · 앨범 {a.albums}개 확인 · {a.rows.toLocaleString()}행{a.joins ? " · 기록에 있는 이름과 합쳐져요" : ""}{a.linked ? " · 공동 크레딧으로 묶여 세는 이름" : ""}</span>
            </span>
          </label>
        ))}
        {plan.artists.length === 0 && <div style={{ color: MUTED }}>바꿀 아티스트가 없어요.</div>}
      </div>
      {plan.mapped.length > 0 && (
        <div style={{ color: MUTED, fontSize: "0.82rem", marginTop: 4 }}>
          이미 병합 규칙이 있어서 건드리지 않은 아티스트 {plan.mapped.length}명: {plan.mapped.map((m) => m.artist).join(", ")} — 규칙을 바꾸려면 병합 화면에서 하세요.
        </div>
      )}
      {plan.ambiguous.length > 0 && (
        <div style={{ color: MUTED, fontSize: "0.82rem", marginTop: 4 }}>
          MusicBrainz 이름이 앨범마다 달라서 건너뛴 아티스트: {plan.ambiguous.map((a) => `${a.artist} (${a.options.join(" / ")})`).join(", ")} — 앨범 이름 맞추기에서 하나씩 바꿔 주세요.
        </div>
      )}

      <div style={section}>앨범 이름 ({plan.albums.length}개: 후보가 하나뿐인 것)</div>
      <div style={{ color: MUTED, fontSize: "0.8rem", marginBottom: 4 }}>‘이름이 사실상 같음’(The·EP·Single 차이뿐)만 미리 선택해 뒀어요. 나머지는 다른 앨범일 수 있어서 직접 보고 고르세요.</div>
      <div style={{ maxHeight: 320, overflowY: "auto" }}>
        {plan.albums.map((a) => (
          <label key={albumKey(a)} style={line}>
            <input type="checkbox" checked={albums.has(albumKey(a))} onChange={() => toggle(albums, albumKey(a), setAlbums)} />
            <span style={{ flex: 1 }}>
              {a.album} → <strong>{a.to}</strong>
              <span style={{ color: MUTED, fontSize: "0.8rem" }}> · {a.artist}{a.year ? ` · ${a.year}` : ""} · {a.safe ? "이름이 사실상 같음" : "직접 확인 필요"}</span>
            </span>
          </label>
        ))}
        {plan.albums.length === 0 && <div style={{ color: MUTED }}>바꿀 앨범이 없어요.</div>}
      </div>

      <div style={{ marginTop: "0.8rem" }}>
        {!confirm ? (
          <button type="button" disabled={busy || nA + nB === 0} onClick={() => setConfirm(true)} style={smallBtn(!busy && nA + nB > 0)}>선택한 {nA + nB}개 바꾸기</button>
        ) : (
          <div style={{ padding: "0.5rem 0.7rem", border: LINE, borderRadius: 8, fontSize: "0.88rem" }}>
            아티스트 {nA}명(모든 기록 약 {rowsA.toLocaleString()}행)과 앨범 {nB}개의 이름을 MusicBrainz 이름으로 바꿉니다. 바꾸기 전 백업이 남고, 앞으로 가져오는 기록에도 같은 이름이 적용돼요 (병합 화면에서 되돌릴 수 있어요).
            <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
              <button type="button" disabled={busy} onClick={apply} style={smallBtn(!busy)}>{busy ? "바꾸는 중… (잠시 걸려요)" : "바꾸기"}</button>
              <button type="button" disabled={busy} onClick={() => setConfirm(false)} style={smallBtn(!busy, false)}>취소</button>
            </div>
          </div>
        )}
        {error && <div style={{ color: "#e07070", fontSize: "0.82rem", marginTop: 4 }}>{error}</div>}
      </div>
    </div>
  );
}

export function AlbumRegistry() {
  const [filter, setFilter] = useState<State>("unregistered");
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<Counts | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const load = useCallback(
    (offset: number, append: boolean) => {
      setLoading(true);
      setError(null);
      const params = new URLSearchParams({ state: filter, q: debounced, offset: String(offset), limit: String(PAGE) });
      fetch(`${BASE_URL}/api/album-registry?${params}`)
        .then((r) => r.json())
        .then((d: Page) => {
          if (d.error) {
            setError(d.error);
            return;
          }
          setTotal(d.total);
          setCounts(d.counts);
          setRunning(d.running);
          setItems((cur) => (append ? [...cur, ...d.items] : d.items));
        })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    },
    [filter, debounced],
  );
  useEffect(() => load(0, false), [load]);

  // 전부 확인하기: 서버가 백그라운드로 돌린다 (화면을 닫아도 계속됨). 도는 동안은 몇 초마다 개수만 새로 받고, 끝나면 목록을 다시 불러온다.
  const scan = () => {
    setError(null);
    setNotice(null);
    fetch(`${BASE_URL}/api/album-registry/scan`, { method: "POST" })
      .then((r) => r.json())
      .then((d: { started: boolean; error?: string }) => {
        if (d.error) setError(d.error);
        setRunning(true);
      })
      .catch((e) => setError(e.message));
  };

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      fetch(`${BASE_URL}/api/album-registry?state=${filter}&q=&offset=0&limit=1`)
        .then((r) => r.json())
        .then((d: Page) => {
          if (d.error) return;
          setCounts(d.counts);
          if (!d.running) {
            setRunning(false);
            setNotice("확인이 끝났어요.");
            load(0, false);
          }
        })
        .catch(() => {});
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [running, filter, load]);

  const renamed = (item: Item, to: string, rows: number, backup: string | null) => {
    setItems((cur) => cur.filter((it) => !(it.artist === item.artist && it.album === item.album)));
    setTotal((n) => Math.max(0, n - 1));
    setNotice(`‘${item.album}’ → ‘${to}’ ${rows.toLocaleString()}행을 바꿨어요${backup ? ` (백업: ${backup})` : ""}. 등록 여부를 바로 점검했어요. 못 찾았다면 ‘바꿨는데도 못 찾음’ 탭에 나와요.`);
    load(0, false);
  };

  // 아티스트 이름이 바뀌면 그 아티스트의 앨범 키가 모두 바뀌므로 목록을 다시 받고, 새 이름으로 다시 확인을 시작한다 (이미 도는 중이면 끝난 뒤에 한 번 더 눌러야 한다)
  const artistRenamed = (item: Item, to: string, rows: number, backup: string | null, joined: boolean) => {
    setNotice(`아티스트 ‘${item.artist}’ → ‘${to}’ ${joined ? "(합쳐짐) " : ""}${rows.toLocaleString()}행을 바꿨어요${backup ? ` (백업: ${backup})` : ""}. 이 아티스트의 앨범은 새 이름으로 다시 확인해요.`);
    fetch(`${BASE_URL}/api/album-registry/scan`, { method: "POST" })
      .then((r) => r.json())
      .then((d: { started: boolean }) => {
        if (d.started) setRunning(true);
        else setNotice((n) => `${n ?? ""} 지금 돌고 있는 확인은 옛 이름 기준이라, 끝나면 ‘전부 확인하기’를 한 번 더 눌러 주세요.`);
      })
      .catch(() => {})
      .finally(() => load(0, false));
  };

  const changed = (next: Item) => {
    // 상태가 바뀌어 지금 보는 목록에서 빠지면 뺀다 (그대로 두기·숨김 해제·다시 확인해서 등록됨으로 바뀐 경우)
    setItems((cur) => (next.state !== filter ? cur.filter((it) => !(it.artist === next.artist && it.album === next.album)) : cur.map((it) => (it.artist === next.artist && it.album === next.album ? next : it))));
    if (next.state !== filter) setTotal((n) => Math.max(0, n - 1));
    load(0, false);
  };

  const unchecked = counts?.unchecked ?? 0;
  return (
    <div style={{ border: LINE, borderRadius: 8, padding: "0.8rem 1rem", margin: "0.5rem 0 1rem" }}>
      <p style={{ color: MUTED, fontSize: "0.85rem", margin: "0 0 0.7rem" }}>
        MusicBrainz 에 등록된 이름과 다르게 적힌 앨범을 찾아요. 이름이 다르면 커버·연도·태그를 자동으로 못 찾아요. (예: ‘To Heart’ → ‘To Heart Original Sound Track’)
        후보는 보여 주기만 하고, 고른 것만 바꿔요. 바꾸는 것은 <strong>앨범 이름</strong>이고 아티스트는 그대로예요.
        확인은 재생 많은 순으로 백그라운드에서 쉬지 않고 이어서 하고(앨범 하나에 1~3초), 스크롭을 불러올 때마다 새 앨범도 자동으로 확인해요.
        터미널에서는 <code>.venv/bin/python scripts/check_album_registry.py</code>
      </p>
      <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", flexWrap: "wrap" }}>
        <button type="button" disabled={running || unchecked === 0} onClick={scan} style={smallBtn(!running && unchecked > 0)}>
          {running ? "확인하는 중… (닫아도 계속돼요)" : unchecked === 0 && counts ? "모두 확인했어요" : "전부 확인하기"}
        </button>
        {counts && unchecked > 0 && <span style={{ color: MUTED, fontSize: "0.82rem" }}>아직 확인 안 한 앨범 {unchecked.toLocaleString()}개</span>}
        <button type="button" onClick={() => setBulkOpen((v) => !v)} aria-pressed={bulkOpen} style={smallBtn(true, false)}>MusicBrainz 기준으로 한꺼번에 바꾸기</button>
      </div>
      {bulkOpen && (
        <BulkPanel
          onDone={(r) => {
            scan();                       // scan 이 안내 문구를 지우므로 먼저 부르고 아래에서 안내를 쓴다
            setNotice(
              `아티스트 ${r.artists}명(${r.artist_rows.toLocaleString()}행)과 앨범 ${r.albums}개(${r.album_rows.toLocaleString()}행)를 바꿨어요.` +
                (r.skipped.length ? ` 건너뜀 ${r.skipped.length}건: ${r.skipped.slice(0, 3).map((x) => `${x.what} (${x.reason})`).join(" · ")}${r.skipped.length > 3 ? " …" : ""}` : "") +
                (r.backups.length ? ` 백업: ${r.backups.join(", ")}` : "") +
                " 바뀐 이름은 다시 확인해야 해서 ‘전부 확인하기’를 시작했어요.",
            );
            load(0, false);
          }}
        />
      )}
      {notice && <p style={{ fontSize: "0.85rem", margin: "0.5rem 0 0" }}>{notice}</p>}

      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap", marginTop: "0.8rem" }}>
        {FILTERS.map((f) => (
          <button key={f.id} type="button" onClick={() => setFilter(f.id)} aria-pressed={filter === f.id} style={smallBtn(filter === f.id)}>
            {f.label}{counts ? ` ${counts[f.id].toLocaleString()}` : ""}
          </button>
        ))}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="앨범·아티스트 검색"
          aria-label="앨범 검색"
          style={{ flex: 1, minWidth: 160, padding: "0.3rem 0.6rem", borderRadius: 6, border: LINE, background: "transparent", color: "inherit" }}
        />
      </div>
      {error && <p style={{ color: "#e07070" }}>{error}</p>}
      <ul style={{ margin: "0.4rem 0 0", padding: 0 }}>
        {items.map((it) => (
          <Row key={`${it.artist}\t${it.album}`} item={it} onRenamed={renamed} onChanged={changed} onArtistRenamed={artistRenamed} />
        ))}
      </ul>
      {!loading && items.length === 0 && !error && (
        <p style={{ color: MUTED }}>
          {filter === "renamed_missing" ? "바꿨는데도 못 찾는 앨범이 없어요 🎉" : filter === "unregistered" ? (unchecked > 0 ? "등록 안 된 이름이 아직 없어요. 위의 ‘전부 확인하기’를 눌러 보세요." : "등록 안 된 이름이 없어요 🎉") : "해당하는 앨범이 없어요."}
        </p>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: "0.8rem", marginTop: "0.5rem" }}>
        {items.length < total && (
          <button type="button" disabled={loading} onClick={() => load(items.length, true)} style={smallBtn(false)}>더 보기 ({items.length.toLocaleString()} / {total.toLocaleString()})</button>
        )}
        {loading && <span style={{ color: MUTED, fontSize: "0.85rem" }}>불러오는 중…</span>}
      </div>
    </div>
  );
}

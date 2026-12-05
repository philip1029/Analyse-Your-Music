import { useCallback, useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { BASE_URL } from "./config";
import { Cover } from "./Cover";
import { LINE, RankRow, fmtDuration } from "./RankRow";
import { agoText, fmtHM } from "./format";
import { Num, Skeleton } from "./motion";
import { RymLink } from "./RymLink";
import { ShareButton } from "./Share";
import { HeartButton } from "./Favorites";
import { SelectionButton } from "./Selection";
import { CAT } from "./theme";
import { CoverEditor, type CoverTarget } from "./CoverFix";
import type { DetailTarget } from "./detail";

// 아티스트 / 앨범 / 곡 상세 화면. 예전에는 Library.tsx 안에 있었고, 지금은 오른쪽 서랍(DetailDrawer.tsx)이 보여 준다.
// 화면 내용은 그대로이고, 다른 대상으로 이동하는 방법만 openDetail(주소 해시) 로 바뀌었다.

export type Category = "artist" | "album" | "track";

export type Item = { name: string; artist: string | null; album?: string | null; count: number; duration?: number | null; seconds?: number };

type Rank = { plays: number | null; time: number | null; total: number };

type ArtistDetail = { name: string; rank?: Rank; scrobbles: number; seconds: number; first_played: string; last_played: string; albums_count: number; tracks_count: number; albums: Item[]; tracks: Item[] };

type AlbumDetail = { name: string; rank?: Rank; artist: string | null; scrobbles: number; seconds: number; first_played: string; last_played: string; tracks_count: number; tracks: Item[] };

type Play = { time: string; album: string | null; artist: string | null; source: string | null };

type TrackDetail = {
  name: string;
  rank?: Rank;
  artist: string | null;
  album: string | null;
  scope_album: string | null;
  albums: { name: string; count: number }[];
  duration?: number | null;
  scrobbles: number;
  seconds: number;
  first_played: string;
  last_played: string;
  offset: number;
  plays: Play[];
};

export const PAGE = 50;
export const PREVIEW = 10;

export const label: CSSProperties = { fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.03em", color: "#999", textTransform: "uppercase" };
export const bigNumber: CSSProperties = { fontSize: "1.5rem", fontWeight: 700, whiteSpace: "nowrap" };

function Stat({ title, value, sub }: { title: string; value: string | number; sub?: string }) {
  return (
    <div>
      <div style={label}>{title}</div>
      <div style={bigNumber}>{typeof value === "number" ? <Num value={value} /> : value}</div>
      {sub && <div style={{ color: "#999", fontSize: "0.85rem" }}>{sub}</div>}
    </div>
  );
}

// 전체 중 순위를 눈에 띄게 (재생 횟수 순위 / 청취 시간 순위). 순위는 선택한 기간 안의 기록 기준
function RankStats({ rank, noun }: { rank?: Rank; noun: string }) {
  if (!rank || rank.plays === null) return null;
  const total = `${rank.total.toLocaleString()}${noun} 중`;
  return (
    <>
      <Stat title="Rank · 재생" value={`#${rank.plays.toLocaleString()}`} sub={total} />
      {rank.time !== null && <Stat title="Rank · 시간" value={`#${rank.time.toLocaleString()}`} sub={total} />}
    </>
  );
}

// 앞쪽 N개만 보여 주다가 "더 보기"로 전부 펼치는 순위 구역 (아티스트 상세의 앨범/곡)
function RankSection({ title, items, kind, onOpen, showArtist = false }: { title: string; items: Item[]; kind: Category; onOpen: (i: Item) => void; showArtist?: boolean }) {
  const [all, setAll] = useState(false);
  if (items.length === 0) return null;
  const shown = all ? items : items.slice(0, PREVIEW);
  const max = items[0].count;
  return (
    <section style={{ marginTop: "1.5rem" }}>
      <h3 style={{ fontWeight: 400, borderLeft: `4px solid ${CAT[kind].main}`, paddingLeft: "0.6rem" }}>{title}</h3>
      {shown.map((it, i) => (
        <RankRow key={`${it.artist}|${it.name}`} rank={i + 1} item={it} max={max} kind={kind} showArtist={showArtist} onOpen={() => onOpen(it)} />
      ))}
      {items.length > PREVIEW && (
        <div style={{ textAlign: "right", marginTop: "0.5rem" }}>
          <button onClick={() => setAll(!all)} style={{ background: "none", border: "none", color: "#6a9bd8", cursor: "pointer" }}>
            {all ? "접기" : `더 보기 (${items.length}개)`}
          </button>
        </div>
      )}
    </section>
  );
}

export function LinkButton({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button onClick={onClick} style={{ background: "none", border: "none", padding: 0, color: "#6a9bd8", cursor: "pointer", font: "inherit" }}>
      {children}
    </button>
  );
}

// 순위 행에서 누른 항목 → 상세 대상. scopeToAlbum: 앨범 상세의 곡 행에서 열 때는 "이 앨범에서 들은 기록만" 보여 준다
export function itemTarget(kind: Category, it: Item, scopeToAlbum = false): DetailTarget {
  if (kind === "artist") return { kind: "artist", name: it.name };
  if (kind === "album") return { kind: "album", name: it.name, artist: it.artist };
  return { kind: "track", name: it.name, artist: it.artist, album: scopeToAlbum ? (it.album ?? null) : null };
}

function useFetched<T>(path: string, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    fetch(`${BASE_URL}${path}`)
      .then((res) => res.json())
      .then((d) => {
        if (cancelled) return;
        if (d.error) setError(d.error);
        else setData(d as T);
      })
      .catch((e) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, error };
}

export function ArtistView({ name, query, onOpen }: { name: string; query: (e?: Record<string, string | number>) => string; onOpen: (k: Category, i: Item) => void }) {
  const { data, error } = useFetched<ArtistDetail>(`/api/library/artist${query({ name })}`, [name, query]);
  const [editing, setEditing] = useState<CoverTarget | null>(null);
  const [coverVersion, setCoverVersion] = useState(0);
  if (error) return <p style={{ color: "#d66" }}>{error}</p>;
  if (!data) return <Skeleton lines={5} height={30} />;
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: "0.7rem 1rem", flexWrap: "wrap" }}>
        <Cover key={coverVersion} kind="artist" artist={data.name} size={72} />
        <h2 style={{ margin: 0, flex: "1 1 9rem", minWidth: 0 }}>{data.name}</h2>
        <RymLink term={data.name} type="artist" />
        <button onClick={() => setEditing({ kind: "artist", artist: data.name, label: data.name })} title="아티스트 사진을 직접 지정" style={{ padding: "0.3rem 0.8rem", fontSize: "0.85rem" }}>
          사진 변경
        </button>
        <SelectionButton item={{ kind: "artist", name: data.name, artist: null }} />
        <ShareButton spec={{ kind: "artist", name: data.name }} />
      </div>
      {editing && <CoverEditor target={editing} onClose={() => setEditing(null)} onSaved={() => setCoverVersion((v) => v + 1)} />}
      <div style={{ display: "flex", gap: "1rem 2rem", flexWrap: "wrap", margin: "1.2rem 0" }}>
        <Stat title="Scrobbles" value={data.scrobbles} />
        <Stat title="Time" value={fmtHM(data.seconds)} />
        <RankStats rank={data.rank} noun="명" />
        <Stat title="Albums" value={data.albums_count} />
        <Stat title="Tracks" value={data.tracks_count} />
        <Stat title="First" value={data.first_played} sub={agoText(data.first_played)} />
        <Stat title="Last" value={data.last_played} sub={agoText(data.last_played)} />
      </div>
      <RankSection title="Albums" items={data.albums} kind="album" onOpen={(i) => onOpen("album", i)} />
      <RankSection title="Tracks" items={data.tracks} kind="track" onOpen={(i) => onOpen("track", i)} />
    </>
  );
}

export function AlbumView({
  name,
  artist,
  query,
  onOpen,
  onArtist,
}: {
  name: string;
  artist: string | null;
  query: (e?: Record<string, string | number>) => string;
  onOpen: (k: Category, i: Item, scopeToAlbum?: boolean) => void;
  onArtist: (n: string) => void;
}) {
  const { data, error } = useFetched<AlbumDetail>(`/api/library/album${query({ name, artist: artist ?? "" })}`, [name, artist, query]);
  const [editing, setEditing] = useState<CoverTarget | null>(null);
  const [coverVersion, setCoverVersion] = useState(0);
  if (error) return <p style={{ color: "#d66" }}>{error}</p>;
  if (!data) return <Skeleton lines={5} height={30} />;
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: "0.7rem 1rem", flexWrap: "wrap" }}>
        <Cover key={coverVersion} kind="album" artist={data.artist} album={data.name} size={72} />
        <div style={{ flex: "1 1 9rem", minWidth: 0 }}>
          <h2 style={{ margin: 0 }}>{data.name}</h2>
          <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap", marginTop: 2 }}>
            {data.artist && <LinkButton onClick={() => onArtist(data.artist as string)}>{data.artist}</LinkButton>}
            <RymLink term={`${data.artist ?? ""} ${data.name}`} type="release" title={`RateYourMusic에서 ‘${data.name}’ 앨범 검색 (아티스트 이름 포함)`} />
            <RymLink term={data.name} type="release" label="제목만" title={`RateYourMusic에서 ‘${data.name}’ 앨범을 제목만으로 검색`} />
          </div>
        </div>
        {data.artist && (
          <button
            onClick={() => setEditing({ kind: "album", artist: data.artist as string, album: data.name, label: `${data.name} — ${data.artist}` })}
            title="앨범 커버를 직접 지정"
            style={{ padding: "0.3rem 0.8rem", fontSize: "0.85rem" }}
          >
            커버 변경
          </button>
        )}
        <SelectionButton item={{ kind: "album", name: data.name, artist: data.artist }} />
        <ShareButton spec={{ kind: "album", name: data.name, artist: data.artist }} />
      </div>
      {editing && <CoverEditor target={editing} onClose={() => setEditing(null)} onSaved={() => setCoverVersion((v) => v + 1)} />}
      <div style={{ display: "flex", gap: "1rem 2rem", flexWrap: "wrap", margin: "1.2rem 0" }}>
        <Stat title="Scrobbles" value={data.scrobbles} />
        <Stat title="Time" value={fmtHM(data.seconds)} />
        <RankStats rank={data.rank} noun="개" />
        <Stat title="Tracks" value={data.tracks_count} />
        <Stat title="First" value={data.first_played} sub={agoText(data.first_played)} />
        <Stat title="Last" value={data.last_played} sub={agoText(data.last_played)} />
      </div>
      <RankSection title="Tracks" items={data.tracks} kind="track" onOpen={(i) => onOpen("track", i, true)} />
    </>
  );
}

export function TrackView({
  name,
  artist,
  album,
  query,
  onArtist,
  onAlbum,
}: {
  name: string;
  artist: string | null;
  album: string | null;
  query: (e?: Record<string, string | number>) => string;
  onArtist: (n: string) => void;
  onAlbum: (n: string, a: string | null) => void;
}) {
  const [plays, setPlays] = useState<Play[]>([]);
  const [head, setHead] = useState<TrackDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // 같은 곡이 여러 앨범에 있으면(원곡/어레인지 앨범 등) "이 앨범만"과 "모든 앨범"을 고를 수 있다
  const [scope, setScope] = useState<string | null>(album);

  const load = useCallback(
    (offset: number) => {
      setLoading(true);
      fetch(`${BASE_URL}/api/library/track${query({ name, artist: artist ?? "", offset, limit: PAGE, album: scope ?? "" })}`)
        .then((res) => res.json())
        .then((d: TrackDetail & { error?: string }) => {
          if (d.error) return setError(d.error);
          if (offset === 0) setHead(d);
          setPlays((prev) => (offset === 0 ? d.plays : [...prev, ...d.plays]));
        })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    },
    [name, artist, scope, query]
  );

  useEffect(() => {
    setPlays([]);
    setError(null);
    load(0);
  }, [load]);

  if (error) return <p style={{ color: "#d66" }}>{error}</p>;
  if (!head) return <Skeleton lines={5} height={30} />;
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: "0.7rem 1rem", flexWrap: "wrap" }}>
        <Cover kind="album" artist={head.artist} album={head.album} size={72} />
        <div style={{ flex: "1 1 9rem", minWidth: 0 }}>
          <h2 style={{ margin: 0 }}>
            {head.name}
            {head.duration ? <span style={{ fontWeight: 400, color: "#999" }}> ({fmtDuration(head.duration)})</span> : null}
          </h2>
          <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
            <RymLink term={`${head.artist ?? ""} ${head.name}`} type="song" title={`RateYourMusic에서 ‘${head.name}’ 곡 검색 (아티스트 이름 포함)`} />
            {head.artist && <LinkButton onClick={() => onArtist(head.artist as string)}>{head.artist}</LinkButton>}
            {head.album && (
              <span style={{ color: "#999" }}>
                {" · "}
                <LinkButton onClick={() => onAlbum(head.album as string, head.artist)}>{head.album}</LinkButton>
              </span>
            )}
          </div>
        </div>
        <HeartButton artist={head.artist} name={head.name} size={28} />
        <ShareButton spec={{ kind: "track", name: head.name, artist: head.artist, album: scope }} />
      </div>
      <div style={{ display: "flex", gap: "1rem 2rem", flexWrap: "wrap", margin: "1.2rem 0" }}>
        <Stat title="Scrobbles" value={head.scrobbles} />
        <Stat title="Time" value={fmtHM(head.seconds)} />
        <RankStats rank={head.rank} noun="곡" />
        <Stat title="First" value={head.first_played} sub={agoText(head.first_played)} />
        <Stat title="Last" value={head.last_played} sub={agoText(head.last_played)} />
      </div>
      {head.albums.length > 1 && (
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap", marginBottom: "1rem" }}>
          <span style={{ color: "#999", fontSize: "0.85rem" }}>이 곡은 {head.albums.length}개 앨범에 들어 있어요:</span>
          {[
            { label: `모든 앨범 (${head.albums.reduce((a, b) => a + b.count, 0)})`, value: null as string | null },
            ...head.albums.map((a) => ({ label: `${a.name} (${a.count})`, value: a.name as string | null })),
          ].map((o) => (
            <button
              key={o.label}
              onClick={() => setScope(o.value)}
              style={{ padding: "0.25rem 0.7rem", fontSize: "0.85rem", fontWeight: scope === o.value ? 700 : 400, border: scope === o.value ? "2px solid #8884d8" : "1px solid #666" }}
            >
              {o.label}
            </button>
          ))}
        </div>
      )}
      {plays.map((p, i) => (
        <div key={i} style={{ display: "flex", gap: "1rem", padding: "0.55rem 0.25rem", borderBottom: LINE, alignItems: "baseline" }}>
          <span style={{ fontWeight: 700, flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{head.name}</span>
          <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p.album ?? ""}</span>
          {p.source && (
            <span title={p.source === "A" ? "Apple Music 기록 유래" : p.source === "M" ? "보관함의 로컬 파일 재생 (마지막 재생만 실제 시각, 나머지는 추정)" : "Last.fm 기록"} style={{ fontSize: "0.7rem", color: "#999", border: LINE, borderRadius: 3, padding: "0 4px" }}>
              {p.source}
            </span>
          )}
          <span style={{ color: "#999", whiteSpace: "nowrap" }}>{p.time}</span>
        </div>
      ))}
      {plays.length < head.scrobbles && (
        <div style={{ textAlign: "center", margin: "1rem 0" }}>
          <button disabled={loading} onClick={() => load(plays.length)} style={{ padding: "0.5rem 1.2rem" }}>
            {loading ? "불러오는 중..." : `더 보기 (${plays.length}/${head.scrobbles})`}
          </button>
        </div>
      )}
    </>
  );
}

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { BASE_URL } from "./config";
import { invalidateCover } from "./Cover";
import { CoverEditor, type CoverTarget } from "./CoverFix";
import { useDetail } from "./detail";
import { yearRange, type PeriodRange } from "./PeriodBar";
import { drawBrand, fetchUsername, loadImage, logoReady } from "./Share";
import { currentYear } from "./tz";
import {
  DEFAULT_OPTIONS, FONT_MAX, FONT_MIN, GAP_MAX, GAP_PRESETS, MAX_CANVAS_PIXELS, MAX_CANVAS_PIXELS_TOUCH, MIN_CELL, fitCell, namesOn, renderTopster, textPerCell,
  type Layout, type NameCell, type TopsterOptions,
} from "./topsterCanvas";

// 탑스터: 앨범 커버를 N×M 격자로 모은 이미지 (docs/topster-plan.md). 그리기는 topsterCanvas.ts, 후보·저장은 /api/topster/*.
//  - TopsterProvider 가 "편집 중인 탑스터" 하나를 들고 있어서(이 브라우저에 초안으로 기억), 앨범 상세 등 어디서든 "탑스터에 추가"가 같은 곳에 담긴다.
//  - 칸은 이름(아티스트·앨범)만 저장하고, 커버·재생 수는 지금 기록에서 다시 찾는다 (이름 병합 뒤에도 이어진다).
//  - "손댄 칸"은 고정(pinned)이다. 프리셋을 다시 채울 때 고정 칸을 유지할지 묻는다.

export type Slot = { artist: string | null; album: string; pinned: boolean; cover_url: string | null; found: boolean; count: number } | null;
type PresetId = "top" | "genre" | "decade" | "artist";
type PeriodMode = "all" | "global" | "year" | "custom";
type Metric = "plays" | "time";
export type PresetState = { id: PresetId; metric: Metric; period: PeriodMode; year: number; start: string; end: string; genre: string; decade: number | null; artist: string };
export type Doc = { id: string | null; name: string; cols: number; rows: number; options: TopsterOptions; preset: PresetState; slots: Slot[] };

const DEFAULT_COLS = 5;
const DEFAULT_ROWS = 5;
const MAX_N = 10;
const SIZES = [3, 4, 5, 6, 7, 10];
const PREVIEW_PX = 1000;                    // 미리보기 캔버스의 목표 가로 픽셀 (저장은 옵션의 칸 크기)
const MAX_LIMIT = 100;
const DRAFT_KEY = "aym.topster.draft";

const nk = (s: string) => s.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "") || s.toLowerCase();
const normKey = (artist: string | null, album: string) => `${nk(artist ?? "")}\t${nk(album)}`;
const clampInt = (v: unknown, lo: number, hi: number, fallback: number) => {
  const n = Math.round(Number(v));
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
};
const emptySlots = (n: number): Slot[] => Array.from({ length: n }, () => null);
const resizeSlots = (slots: Slot[], n: number): Slot[] => (slots.length >= n ? slots.slice(0, n) : [...slots, ...emptySlots(n - slots.length)]);
const pct = (x: number) => `${Math.round(x * 100)}%`;

function defaultPreset(): PresetState {
  return { id: "top", metric: "plays", period: "all", year: currentYear(), start: "", end: "", genre: "", decade: null, artist: "" };
}

function defaultDoc(): Doc {
  return { id: null, name: "", cols: DEFAULT_COLS, rows: DEFAULT_ROWS, options: { ...DEFAULT_OPTIONS }, preset: defaultPreset(), slots: emptySlots(DEFAULT_COLS * DEFAULT_ROWS) };
}

/** 칸 간격: 숫자(%)면 범위로 자르고, 옛 저장본의 "none/tight/normal" 은 같은 뜻의 숫자로 바꾼다. */
function legacyGap(v: unknown, fallback: number): number {
  const legacy: Record<string, number> = { none: 0, tight: 1.3, normal: 2.6 };
  const n = typeof v === "string" ? legacy[v] : v;
  return typeof n === "number" && Number.isFinite(n) ? Math.round(Math.min(GAP_MAX, Math.max(0, n)) * 10) / 10 : fallback;
}

function mergeOptions(raw: unknown): TopsterOptions {
  const o = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = DEFAULT_OPTIONS;
  const bool = (k: keyof TopsterOptions, def: boolean) => (typeof o[k] === "boolean" ? (o[k] as boolean) : def);
  return {
    names: bool("names", d.names), artist: bool("artist", d.artist), album: bool("album", d.album), rank: bool("rank", d.rank),
    bg: o.bg === "white" ? "white" : "black",
    gap: legacyGap(o.gap, d.gap),
    font: typeof o.font === "number" && Number.isFinite(o.font) ? clampInt(o.font, FONT_MIN, FONT_MAX, d.font) : d.font,
    cell: o.cell === 200 || o.cell === 400 ? (o.cell as 200 | 400) : 300,
    title: typeof o.title === "string" ? o.title.slice(0, 80) : "",
    show_title: bool("show_title", d.show_title), show_user: bool("show_user", d.show_user), show_period: bool("show_period", d.show_period), show_logo: bool("show_logo", d.show_logo),
  };
}

function mergePreset(raw: unknown): PresetState {
  const p = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = defaultPreset();
  const id: PresetId = p.id === "genre" || p.id === "decade" || p.id === "artist" ? p.id : "top";
  const period: PeriodMode = p.period === "global" || p.period === "year" || p.period === "custom" ? p.period : "all";
  return {
    id, metric: p.metric === "time" ? "time" : "plays", period, year: clampInt(p.year, 1900, 2200, d.year),
    start: typeof p.start === "string" ? p.start : "", end: typeof p.end === "string" ? p.end : "",
    genre: typeof p.genre === "string" ? p.genre : "", decade: typeof p.decade === "number" ? p.decade : null, artist: typeof p.artist === "string" ? p.artist : "",
  };
}

function toSlots(raw: unknown, n: number, pinnedAll = false): Slot[] {
  const list = Array.isArray(raw) ? raw : [];
  return resizeSlots(
    list.slice(0, n).map((s): Slot => {
      const r = s as { artist?: unknown; album?: unknown; pinned?: unknown } | null;
      if (!r || typeof r.album !== "string" || !r.album.trim()) return null;
      return { artist: typeof r.artist === "string" && r.artist ? r.artist : null, album: r.album, pinned: pinnedAll || r.pinned === true, cover_url: null, found: true, count: 0 };
    }),
    n,
  );
}

function docFrom(raw: Record<string, unknown>, pinnedAll = false): Doc {
  const cols = clampInt(raw.cols, 1, MAX_N, DEFAULT_COLS);
  const rows = clampInt(raw.rows, 1, MAX_N, DEFAULT_ROWS);
  return {
    id: typeof raw.id === "string" ? raw.id : null, name: typeof raw.name === "string" ? raw.name : "", cols, rows,
    options: mergeOptions(raw.options), preset: mergePreset(raw.preset), slots: toSlots(raw.slots, cols * rows, pinnedAll),
  };
}

function readDraft(): Doc {
  try {
    const raw = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "null");
    if (raw && typeof raw === "object") return docFrom(raw as Record<string, unknown>);
  } catch { /* 초안이 없거나 깨졌으면 새로 시작 */ }
  return defaultDoc();
}

const draftOf = (d: Doc) => ({ ...d, slots: d.slots.map((s) => (s ? { artist: s.artist, album: s.album, pinned: s.pinned } : null)) });

// ---------------------------------------------------------------- 지금 기록에서 칸 다시 찾기

type Resolved = { empty?: boolean; found?: boolean; artist?: string | null; album?: string; count?: number; cover_url?: string | null };

async function resolveSlots(slots: Slot[]): Promise<Resolved[]> {
  const body = JSON.stringify({ slots: slots.map((s) => (s ? { artist: s.artist ?? "", album: s.album, pinned: s.pinned } : null)) });
  const res = await fetch(`${BASE_URL}/api/topster/resolve`, { method: "POST", headers: { "Content-Type": "application/json" }, body });
  const d = await res.json();
  return Array.isArray(d.slots) ? d.slots : [];
}

/** 찾은 결과를 칸에 합친다. 그 사이 칸이 다른 앨범으로 바뀌었으면(보낼 때의 이름과 다르면) 건드리지 않는다. */
function mergeResolved(current: Slot[], sent: Slot[], res: Resolved[], only?: number[]): Slot[] {
  return current.map((s, i) => {
    const was = sent[i], r = res[i];
    if (!s || !was || !r || (only && !only.includes(i)) || normKey(s.artist, s.album) !== normKey(was.artist, was.album)) return s;
    if (r.empty) return s;
    return r.found
      ? { ...s, artist: r.artist ?? null, album: r.album ?? s.album, cover_url: r.cover_url ?? null, found: true, count: r.count ?? 0 }
      : { ...s, cover_url: null, found: false, count: 0 };
  });
}

// ---------------------------------------------------------------- 편집 중인 탑스터 (앱 전체에서 공유)

type Ctx = {
  doc: Doc;
  setDoc: (f: (d: Doc) => Doc) => void;
  addAlbum: (artist: string | null, album: string) => "added" | "exists" | "full";
  has: (artist: string | null, album: string) => boolean;
  refresh: (indices?: number[]) => void;
};
const TopsterContext = createContext<Ctx | null>(null);
export const useTopster = () => useContext(TopsterContext);

export function TopsterProvider({ children }: { children: ReactNode }) {
  const [doc, setDocState] = useState<Doc>(readDraft);
  const docRef = useRef(doc);
  docRef.current = doc;
  const setDoc = useCallback((f: (d: Doc) => Doc) => setDocState(f), []);

  useEffect(() => {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(draftOf(doc)));
    } catch { /* 저장이 막힌 브라우저에서도 화면은 동작한다 */ }
  }, [doc]);

  const refresh = useCallback((indices?: number[]) => {
    const sent = docRef.current.slots;
    if (!sent.some((s) => s)) return;
    resolveSlots(sent)
      .then((res) => setDocState((d) => ({ ...d, slots: mergeResolved(d.slots, sent, res, indices) })))
      .catch(() => {});
  }, []);

  useEffect(() => refresh(), [refresh]);                  // 초안의 칸을 지금 기록으로 다시 찾는다 (처음 한 번)

  const has = useCallback((artist: string | null, album: string) => doc.slots.some((s) => s && normKey(s.artist, s.album) === normKey(artist, album)), [doc.slots]);

  const addAlbum = useCallback((artist: string | null, album: string) => {
    const cur = docRef.current;
    if (cur.slots.some((s) => s && normKey(s.artist, s.album) === normKey(artist, album))) return "exists" as const;
    const idx = cur.slots.findIndex((s) => s === null);
    if (idx < 0) return "full" as const;
    const slot: Slot = { artist, album, pinned: true, cover_url: null, found: true, count: 0 };
    setDocState((d) => ({ ...d, slots: d.slots.map((s, i) => (i === idx ? slot : s)) }));
    resolveSlots([slot])
      .then((res) => setDocState((d) => ({ ...d, slots: mergeResolved(d.slots, d.slots.map((_, i) => (i === idx ? slot : null)), [...Array(idx).fill({}), ...res], [idx]) })))
      .catch(() => {});
    return "added" as const;
  }, []);

  const value = useMemo(() => ({ doc, setDoc, addAlbum, has, refresh }), [doc, setDoc, addAlbum, has, refresh]);
  return <TopsterContext.Provider value={value}>{children}</TopsterContext.Provider>;
}

// 앨범 상세 등의 "탑스터에 추가" 버튼 (편집 중인 탑스터의 첫 빈 칸에 넣는다)
export function TopsterAddButton({ artist, album }: { artist: string | null; album: string }) {
  const t = useTopster();
  const [note, setNote] = useState<string | null>(null);
  if (!t) return null;
  const inside = t.has(artist, album);
  return (
    <button
      onClick={() => setNote(({ added: "추가했어요", exists: "이미 있어요", full: "칸이 가득 찼어요" } as const)[t.addAlbum(artist, album)])}
      disabled={inside && !note}
      title="편집 중인 탑스터의 빈 칸에 넣어요 (탑스터 구역에서 이어서 편집)"
      style={{ padding: "0.3rem 0.8rem", fontSize: "0.85rem", fontWeight: inside ? 700 : 400 }}
    >
      {note ?? (inside ? "✓ 탑스터에 있음" : "＋ 탑스터에 추가")}
    </button>
  );
}

// ---------------------------------------------------------------- 후보 요청

type Cand = { key: string; artist: string | null; album: string; count: number; first_played: string; year: number | null; cover_url: string | null; genre_src?: "album" | "artist" | null };
type Coverage = { known_plays: number; total_plays: number; pct: number; reliable: boolean; album_plays?: number };
type CandResp = { items: Cand[]; available: number; total_albums: number; coverage: Coverage | null; time_coverage?: Coverage | null; note: string | null; error?: string };
type Info = { decades: { decade: number; label: string; albums: number; plays: number }[]; genres: { name: string; albums: number; plays: number }[] };

type Period = { start?: string; end?: string; label: string };

function periodOf(p: PresetState, global: PeriodRange): Period {
  if (p.period === "global") return { start: global.start, end: global.end, label: global.label };
  if (p.period === "year") return yearRange(p.year);
  if (p.period === "custom" && (p.start || p.end)) return { start: p.start || undefined, end: p.end || undefined, label: `${p.start || "처음"} ~ ${p.end || "지금"}` };
  return { label: "전체 기간" };
}

/** 프리셋에 필요한 값이 다 있는가 (없으면 후보를 부르지 않는다). */
const presetReady = (p: PresetState) => (p.id === "genre" ? !!p.genre : p.id === "decade" ? p.decade !== null : p.id === "artist" ? !!p.artist.trim() : true);

function candQuery(p: PresetState, global: PeriodRange, limit: number): string {
  const per = periodOf(p, global);
  const q = new URLSearchParams({ preset: p.id, limit: String(limit) });
  if (per.start) q.set("start", per.start);
  if (per.end) q.set("end", per.end);
  if (p.metric === "time") q.set("metric", "time");
  if (p.id === "genre") q.set("genre", p.genre);
  if (p.id === "decade" && p.decade !== null) q.set("decade", String(p.decade));
  if (p.id === "artist") q.set("artist", p.artist.trim());
  return q.toString();
}

// ---------------------------------------------------------------- 작은 부품

const LABEL: CSSProperties = { fontSize: "0.78rem", color: "var(--text-3)", margin: "0 0 6px", fontWeight: 600 };
const BOX: CSSProperties = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: "var(--r)", padding: "14px 16px" };
const SMALL_BTN: CSSProperties = { padding: "0.28rem 0.75rem", fontSize: "0.85rem" };

function Seg<T extends string | number>({ value, options, onChange, label }: { value: T | null; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="aym-seg sm scroll" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={String(v)} aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <p style={LABEL}>{label}</p>
      {children}
    </div>
  );
}

type Hit = { name: string; artist: string | null; count: number };

/** 내가 들은 앨범(또는 아티스트)을 이름으로 찾는다 (/api/search, 기간과 상관없이 전체 기록). 들은 적 없는 것은 나오지 않는다. */
function Finder({ kind, placeholder, onPick, onClose }: { kind: "albums" | "artists"; placeholder: string; onPick: (h: Hit) => void; onClose?: () => void }) {
  const [text, setText] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  useEffect(() => {
    const q = text.trim();
    if (!q) return setHits(null);
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      fetch(`${BASE_URL}/api/search?q=${encodeURIComponent(q)}&limit=8`, { signal: ctrl.signal })
        .then((r) => r.json())
        .then((d) => setHits((d[kind] ?? []) as Hit[]))
        .catch(() => {});
    }, 250);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [text, kind]);
  return (
    <div>
      <div style={{ display: "flex", gap: 8 }}>
        <input type="text" value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} autoFocus style={{ flex: 1, minWidth: 0 }} />
        {onClose && <button onClick={onClose} style={SMALL_BTN}>닫기</button>}
      </div>
      {hits && hits.length === 0 && <p className="aym-muted" style={{ margin: "8px 0 0", fontSize: "0.82rem" }}>들은 기록에 없어요. 들은 앨범만 넣을 수 있어요.</p>}
      {hits && hits.length > 0 && (
        <div style={{ marginTop: 6 }}>
          {hits.map((h) => (
            <button key={`${h.artist}|${h.name}`} onClick={() => onPick(h)} style={{ display: "flex", width: "100%", gap: 10, justifyContent: "space-between", textAlign: "left", background: "transparent", padding: "0.4rem 0.3rem", borderRadius: 8 }}>
              <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{h.artist ? `${h.artist} - ${h.name}` : h.name}</span>
              <span className="aym-muted" style={{ fontSize: "0.8rem", flexShrink: 0 }}>{h.count.toLocaleString()}회</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

type Saved = { id: string; name: string; cols: number; rows: number; updated?: string };

// ---------------------------------------------------------------- 탭

export function TopsterTab({ range }: { range: PeriodRange }) {
  const t = useTopster();
  const openDetail = useDetail();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const docRef = useRef<Doc | null>(null);
  const [info, setInfo] = useState<Info | null>(null);
  const [cands, setCands] = useState<CandResp | null>(null);
  const [pending, setPending] = useState<{ resp: CandResp; preset: PresetState } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [imgs, setImgs] = useState<Record<string, HTMLImageElement | null>>({});
  const [failed, setFailed] = useState<Set<string>>(() => new Set());
  const [layout, setLayout] = useState<Layout | null>(null);
  const [username, setUsername] = useState<string | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [swapArmed, setSwapArmed] = useState(false);
  const [picking, setPicking] = useState<number | null>(null);
  const [coverEdit, setCoverEdit] = useState<{ index: number; target: CoverTarget } | null>(null);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [saved, setSaved] = useState<Saved[]>([]);
  const [dataMonths, setDataMonths] = useState<string[]>([]);          // 기록이 있는 달 ("2026-11" ...) — 연도·기간 선택지를 이 범위로 제한한다
  const [advanced, setAdvanced] = useState(false);
  const [exporting, setExporting] = useState(false);
  const started = useRef(false);

  const doc = t?.doc ?? null;
  docRef.current = doc;
  const setDoc = t?.setDoc;
  const n = doc ? doc.cols * doc.rows : 0;
  const globalKey = `${range.start ?? ""}~${range.end ?? ""}`;
  const period = doc ? periodOf(doc.preset, range) : { label: "" };
  const periodKey = doc ? `${period.start ?? ""}~${period.end ?? ""}` : "";

  // 연대·장르 선택지 (고른 기간 안의 기록 기준)
  useEffect(() => {
    if (!doc) return;
    const q = new URLSearchParams();
    if (period.start) q.set("start", period.start);
    if (period.end) q.set("end", period.end);
    const ctrl = new AbortController();
    fetch(`${BASE_URL}/api/topster/presets?${q}`, { signal: ctrl.signal })
      .then((r) => r.json())
      .then((d) => !d.error && setInfo({ decades: d.decades ?? [], genres: d.genres ?? [] }))
      .catch(() => {});
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [periodKey, doc?.preset.period]);

  useEffect(() => {
    fetch(`${BASE_URL}/api/ai-prompt/periods?period=month`)
      .then((r) => r.json())
      .then((d) => setDataMonths(((d.periods ?? []) as { key: string }[]).map((m) => m.key).sort()))
      .catch(() => {});
  }, []);

  const loadSaved = useCallback(() => {
    fetch(`${BASE_URL}/api/topster/saved`).then((r) => r.json()).then((d) => setSaved(d.items ?? [])).catch(() => {});
  }, []);
  useEffect(loadSaved, [loadSaved]);

  // ---- 채우기: 프리셋 후보를 칸에 넣는다. 고정(손댄) 칸이 있으면 유지할지 묻는다.
  const applyCands = useCallback((resp: CandResp, preset: PresetState, keepPinned: boolean) => {
    setDoc?.((d) => {
      const size = d.cols * d.rows;
      const out = emptySlots(size);
      const taken = new Set<string>();
      if (keepPinned) d.slots.forEach((s, i) => { if (s?.pinned && i < size) { out[i] = s; taken.add(normKey(s.artist, s.album)); } });
      const rest = resp.items.filter((c) => !taken.has(normKey(c.artist, c.album)));
      let k = 0;
      for (let i = 0; i < size && k < rest.length; i++) {
        if (out[i]) continue;
        const c = rest[k++];
        out[i] = { artist: c.artist, album: c.album, pinned: false, cover_url: c.cover_url, found: true, count: c.count };
      }
      return { ...d, preset, slots: out };
    });
    setCands(resp);
    setPending(null);
    setSel(null);
    setSwapArmed(false);
  }, [setDoc]);

  const fill = useCallback(async (preset: PresetState, size: number, mode: "auto" | "keep" | "replace" = "auto") => {
    const cur = docRef.current;
    if (!cur || !presetReady(preset)) return;
    const pinned = cur.slots.filter((s) => s?.pinned).length;
    setBusy(true);
    setMsg(null);
    try {
      const resp: CandResp = await (await fetch(`${BASE_URL}/api/topster/candidates?${candQuery(preset, range, Math.min(MAX_LIMIT, size + pinned))}`)).json();
      if (resp.error) return setMsg(resp.error);
      if (pinned > 0 && mode === "auto") return setPending({ resp, preset });
      applyCands(resp, preset, mode !== "replace");
    } catch {
      setMsg("후보를 불러오지 못했어요. 서버가 켜져 있는지 확인해 주세요.");
    } finally {
      setBusy(false);
    }
  }, [range, applyCands]);

  // 처음 열었을 때 칸이 비어 있으면 기본 프리셋(전체 기간 톱 앨범)으로 채운다
  useEffect(() => {
    if (started.current || !doc) return;
    started.current = true;
    if (doc.slots.every((s) => s === null)) fill(doc.preset, doc.cols * doc.rows);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [!!doc]);

  // 전역 기간을 따라가는 설정이면 기간이 바뀔 때 다시 채운다
  const prevGlobal = useRef(globalKey);
  useEffect(() => {
    if (prevGlobal.current === globalKey) return;
    prevGlobal.current = globalKey;
    const cur = docRef.current;
    if (cur && cur.preset.period === "global") fill(cur.preset, cur.cols * cur.rows);
  }, [globalKey, fill]);

  // ---- 커버 이미지 받기 (프록시 경유라 캔버스가 오염되지 않는다)
  const coverKey = doc ? doc.slots.map((s) => s?.cover_url ?? "").join("|") : "";
  useEffect(() => {
    if (!doc) return;
    const need = Array.from(new Set(doc.slots.map((s) => s?.cover_url).filter((u): u is string => !!u && !(u in imgs))));
    if (!need.length) return;
    // 다 받을 때까지 기다리지 않고 받는 대로 칸에 채운다 (처음 보는 커버는 서버가 외부에서 가져와서 오래 걸릴 수 있다).
    // 중간에 칸이 바뀌어도 결과를 버리지 않는다: 같은 주소는 loadImage 가 기억해 두므로 다음에 바로 쓴다.
    // 못 받은 것은 기억하지 않는다 (다음에 칸이 바뀔 때 다시 시도)
    need.forEach((u) =>
      loadImage(u).then((img) => {
        if (img) setImgs((prev) => (u in prev ? prev : { ...prev, [u]: img }));
        else setFailed((prev) => new Set(prev).add(u));
      }),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [coverKey]);

  useEffect(() => {
    if (doc?.options.show_user && username === null) fetchUsername().then(setUsername);
  }, [doc?.options.show_user, username]);

  const headerOf = useCallback((d: Doc, who: string | null, per: Period) => {
    const o = d.options;
    const parts = [o.show_title && o.title ? o.title : "", o.show_user && who ? who : "", o.show_period ? per.label : ""].filter(Boolean);
    return parts.length || o.show_logo ? { text: parts.join("  ·  "), logo: o.show_logo } : null;
  }, []);

  const cellsOf = (d: Doc): NameCell[] => d.slots.map((s) => (s ? { artist: s.artist, album: s.album } : null));
  const imagesOf = (d: Doc) => d.slots.map((s) => (s?.cover_url ? imgs[s.cover_url] ?? null : null));

  // ---- 미리보기 그리기 (저장과 같은 renderTopster, 칸 크기만 작다)
  const drawKey = doc ? JSON.stringify([doc.cols, doc.rows, doc.options, doc.slots.map((s) => s && [s.artist, s.album, s.cover_url]), period.label, username]) : "";
  useEffect(() => {
    const canvas = canvasRef.current;
    const d = docRef.current;
    if (!canvas || !d) return;
    let off = false;
    logoReady.then(() => {
      if (off) return;
      // 미리보기 칸 크기: 이름 열까지 합쳐 가로가 PREVIEW_PX 쯤 되게 (이름 열 폭은 칸 크기에 비례하므로 저장 크기에서 한 번 재서 비율로 쓴다)
      const tpc = namesOn(d.options) ? textPerCell(canvas.getContext("2d") as CanvasRenderingContext2D, cellsOf(d), d.cols, d.options, d.options.cell) : 0;
      const cell = Math.max(MIN_CELL, Math.min(d.options.cell, Math.round(PREVIEW_PX / (d.cols + tpc + (tpc ? 0.4 : 0)))));
      const L = renderTopster(canvas, { cols: d.cols, rows: d.rows, cells: cellsOf(d), images: imagesOf(d), opts: d.options, cell, header: headerOf(d, username, period), drawLogo: drawBrand });
      if (L) setLayout(L);
    });
    return () => { off = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawKey, imgs]);

  if (!t || !doc || !setDoc) return null;

  // ---- 편집 동작
  const pinnedCount = doc.slots.filter((s) => s?.pinned).length;
  const touch = (i: number, slot: Slot) => setDoc((d) => ({ ...d, slots: d.slots.map((s, k) => (k === i ? slot : s)) }));
  const swap = (a: number, b: number) => {
    if (a === b || a < 0 || b < 0 || a >= n || b >= n) return;
    setDoc((d) => {
      const slots = [...d.slots];
      const mark = (s: Slot): Slot => (s ? { ...s, pinned: true } : s);
      [slots[a], slots[b]] = [mark(slots[b]), mark(slots[a])];
      return { ...d, slots };
    });
    setSel(b);
  };
  const clearCell = (i: number) => { touch(i, null); setSel(null); };
  const putAlbum = (i: number, h: Hit) => {
    if (doc.slots.some((s, k) => k !== i && s && normKey(s.artist, s.album) === normKey(h.artist, h.name))) {
      setMsg(`이미 ${doc.slots.findIndex((s) => s && normKey(s.artist, s.album) === normKey(h.artist, h.name)) + 1}번 칸에 있어요.`);
      return;
    }
    touch(i, { artist: h.artist, album: h.name, pinned: true, cover_url: null, found: true, count: h.count });
    setPicking(null);
    setMsg(null);
    window.setTimeout(() => t.refresh([i]), 0);
  };
  const clickCell = (i: number) => {
    if (swapArmed && sel !== null && sel !== i) {
      setSwapArmed(false);
      return swap(sel, i);
    }
    setSwapArmed(false);
    setSel(i === sel ? null : i);
    setPicking(null);
  };

  const changeSize = (cols: number, rows: number) => {
    cols = clampInt(cols, 1, MAX_N, doc.cols);
    rows = clampInt(rows, 1, MAX_N, doc.rows);
    if (cols === doc.cols && rows === doc.rows) return;
    setDoc((d) => ({ ...d, cols, rows, slots: resizeSlots(d.slots, cols * rows) }));
    setSel(null);
    setPicking(null);
    if (pinnedCount === 0) fill(doc.preset, cols * rows, "replace");          // 손댄 칸이 없으면 새 크기에 맞게 다시 채운다 (있으면 크기만 바꾼다)
  };

  const changePreset = (patch: Partial<PresetState>) => {
    let next: PresetState = { ...doc.preset, ...patch };
    if (patch.id && patch.id !== doc.preset.id) {
      if (next.id === "genre" && !next.genre && info?.genres.length) next = { ...next, genre: info.genres[0].name };
      if (next.id === "decade" && next.decade === null && info?.decades.length) next = { ...next, decade: info.decades.reduce((a, b) => (b.plays > a.plays ? b : a)).decade };
    }
    setDoc((d) => ({ ...d, preset: next }));
    fill(next, n);
  };

  const setOpt = (patch: Partial<TopsterOptions>) => setDoc((d) => ({ ...d, options: { ...d.options, ...patch } }));

  // ---- 내보내기
  const coarse = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches;
  const renderFull = async (): Promise<{ canvas: HTMLCanvasElement; cell: number; reduced: boolean }> => {
    const d = docRef.current as Doc;
    await logoReady;
    const urls = Array.from(new Set(d.slots.map((s) => s?.cover_url).filter((u): u is string => !!u)));
    const loaded = Object.fromEntries(await Promise.all(urls.map((u) => loadImage(u).then((img) => [u, img] as const))));
    const canvas = document.createElement("canvas");
    const probe = canvas.getContext("2d");
    if (!probe) throw new Error("이미지를 그릴 수 없어요.");
    const cells = cellsOf(d);
    const header = headerOf(d, username ?? null, periodOf(d.preset, range));
    const fit = fitCell({
      cols: d.cols, rows: d.rows, cell: d.options.cell, gap: d.options.gap, font: d.options.font, header: !!header,
      textPerCell: textPerCell(probe, cells, d.cols, d.options, d.options.cell), limit: coarse ? MAX_CANVAS_PIXELS_TOUCH : MAX_CANVAS_PIXELS,
    });
    renderTopster(canvas, { cols: d.cols, rows: d.rows, cells, images: d.slots.map((s) => (s?.cover_url ? loaded[s.cover_url] ?? null : null)), opts: d.options, cell: fit.cell, header, drawLogo: drawBrand });
    return { canvas, cell: fit.cell, reduced: fit.reduced };
  };
  const toBlob = (c: HTMLCanvasElement) => new Promise<Blob>((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error("이미지가 너무 커서 만들지 못했어요. 칸 크기를 줄여 보세요."))), "image/png"));
  const slug = (s: string) => s.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "").slice(0, 40) || "topster";

  const savePng = async () => {
    setExporting(true);
    setMsg(null);
    try {
      const r = await renderFull();
      const url = URL.createObjectURL(await toBlob(r.canvas));
      const a = Object.assign(document.createElement("a"), { href: url, download: `analyse-your-music_topster_${slug(doc.name)}.png` });
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMsg(r.reduced ? `기기 한계 때문에 칸 크기를 ${r.cell}px 로 줄여 저장했어요.` : null);
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setExporting(false);
    }
  };
  const copyPng = async () => {
    setMsg(null);
    try {
      const item = new ClipboardItem({ "image/png": renderFull().then((r) => toBlob(r.canvas)) });        // 클릭 직후에 만들어 두고 이미지는 나중에 채운다 (Safari)
      await navigator.clipboard.write([item]);
      setMsg("클립보드에 복사했어요.");
    } catch (e) {
      setMsg((e as Error).message || "복사하지 못했어요. PNG 저장을 써 주세요.");
    }
  };
  const canCopy = typeof ClipboardItem !== "undefined" && !!navigator.clipboard?.write;

  // ---- 저장·불러오기
  const post = (item: Record<string, unknown>) =>
    fetch(`${BASE_URL}/api/topster/saved`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ item }) }).then((r) => r.json());
  const body = (d: Doc) => {
    const { id: pid, ...params } = d.preset;
    return { name: d.name.trim(), cols: d.cols, rows: d.rows, options: d.options, preset: { id: pid, params }, slots: d.slots.map((s) => (s ? { artist: s.artist ?? "", album: s.album, pinned: s.pinned } : null)) };
  };
  const save = async (asNew: boolean) => {
    if (!doc.name.trim()) return setMsg("저장할 이름을 적어 주세요.");
    const r = await post({ ...body(doc), id: asNew ? undefined : doc.id ?? undefined }).catch(() => ({ error: "저장하지 못했어요." }));
    if (r.error) return setMsg(r.error);
    setDoc((d) => ({ ...d, id: r.item.id }));
    setSaved(r.items ?? []);
    setMsg("저장했어요.");
  };
  const load = async (id: string) => {
    const d = await fetch(`${BASE_URL}/api/topster/saved`).then((r) => r.json()).catch(() => null);
    const item = (d?.items ?? []).find((i: { id: string }) => i.id === id);
    if (!item) return setMsg("저장한 탑스터를 찾지 못했어요.");
    const preset = item.preset ? { id: item.preset.id, ...(item.preset.params ?? {}) } : null;
    const next = docFrom({ ...item, preset }, true);                          // 불러온 칸은 모두 고정: 프리셋을 다시 적용해도 내용이 바뀌지 않게
    setDoc(() => next);
    setSel(null);
    setPicking(null);
    setCands(null);
    setPending(null);
    setMsg(null);
    window.setTimeout(() => t.refresh(), 0);
  };
  const duplicate = async (s: Saved) => {
    const d = await fetch(`${BASE_URL}/api/topster/saved`).then((r) => r.json()).catch(() => null);
    const item = (d?.items ?? []).find((i: { id: string }) => i.id === s.id);
    if (!item) return;
    const r = await post({ ...item, id: undefined, name: `${item.name} 복사본`.slice(0, 60) });
    if (r.error) return setMsg(r.error);
    setSaved(r.items ?? []);
  };
  const remove = async (s: Saved) => {
    if (!window.confirm(`"${s.name}" 을(를) 지울까요? 되돌릴 수 없어요.`)) return;
    const r = await fetch(`${BASE_URL}/api/topster/saved?id=${encodeURIComponent(s.id)}`, { method: "DELETE" }).then((x) => x.json()).catch(() => null);
    if (!r?.ok) return setMsg("지우지 못했어요.");
    setSaved(r.items ?? []);
    if (doc.id === s.id) setDoc((d) => ({ ...d, id: null }));
  };
  const startNew = () => {
    if (doc.slots.some((s) => s) && !window.confirm("지금 편집 중인 내용을 지우고 새로 시작할까요? 저장하지 않은 것은 사라져요.")) return;
    const fresh = defaultDoc();
    setDoc(() => fresh);
    setSel(null);
    setPicking(null);
    setPending(null);
    fill(fresh.preset, fresh.cols * fresh.rows, "replace");
  };

  // ---- 상태 한 줄
  const filled = doc.slots.filter((s) => s).length;
  const noCover = doc.slots.filter((s) => s && s.found && !s.cover_url).length;
  const missing = doc.slots.filter((s) => s && !s.found).length;
  const loading = doc.slots.filter((s) => s?.cover_url && !imgs[s.cover_url] && !failed.has(s.cover_url)).length;
  const broken = doc.slots.filter((s) => s?.cover_url && !imgs[s.cover_url] && failed.has(s.cover_url)).length;
  const fromArtist = doc.preset.id === "genre" && cands ? cands.items.slice(0, n).filter((c) => c.genre_src === "artist").length : 0;
  const status = [
    loading ? `커버 ${loading}장 불러오는 중` : "",
    cands && cands.available < n && pinnedCount === 0 ? `후보가 ${cands.available}개뿐이라 나머지는 빈 칸이에요` : "",
    noCover ? `커버 없는 칸 ${noCover}` : "",
    broken ? `커버를 받지 못한 칸 ${broken}` : "",
    missing ? `앨범을 찾지 못한 칸 ${missing}` : "",
    cands?.coverage && (doc.preset.id === "genre" || doc.preset.id === "decade")
      ? `${doc.preset.id === "genre" ? "장르" : "발매 연도"}를 아는 재생 ${pct(cands.coverage.pct)}${cands.coverage.reliable ? "" : " (적어서 참고만)"}` : "",
    fromArtist ? `${fromArtist}칸은 아티스트 태그 기준` : "",
    doc.preset.metric === "time" && cands?.time_coverage ? `곡 길이를 아는 재생 ${pct(cands.time_coverage.pct)}${cands.time_coverage.reliable ? "" : " (적어서 참고만)"}` : "",
  ].filter(Boolean);

  const selSlot = sel !== null ? doc.slots[sel] : null;
  // 기록이 있는 연도만 고를 수 있게 한다 (아직 못 불러왔으면 지금 연도 하나)
  const years = dataMonths.length ? Array.from(new Set(dataMonths.map((k) => Number(k.slice(0, 4))))).sort((a, b) => b - a) : [currentYear()];
  const hasThis = years.includes(currentYear()), hasLast = years.includes(currentYear() - 1);
  const dateMin = dataMonths.length ? `${dataMonths[0]}-01` : undefined;
  const dateMax = dataMonths.length ? `${dataMonths[dataMonths.length - 1]}-31` : undefined;
  const o = doc.options;

  return (
    <div className="tp-wrap">
      {/* 미리보기: 저장하는 이미지와 같은 그림 (화면 폭에 맞춰 줄여서 보여 준다) */}
      <div style={{ minWidth: 0 }}>
        <div className="tp-stage" style={{ aspectRatio: layout ? `${layout.width} / ${layout.height}` : undefined }}>
          <canvas ref={canvasRef} aria-label="탑스터 미리보기" />
          {layout && Array.from({ length: n }, (_, i) => {
            const x = layout.colX[i % layout.cols], y = layout.rowY[Math.floor(i / layout.cols)];
            const s = doc.slots[i];
            return (
              <button
                key={i}
                className={`tp-cell${sel === i ? " sel" : ""}`}
                style={{ left: `${(x / layout.width) * 100}%`, top: `${(y / layout.height) * 100}%`, width: `${(layout.cell / layout.width) * 100}%`, height: `${(layout.cell / layout.height) * 100}%` }}
                aria-label={s ? `${i + 1}번 칸: ${s.artist ? s.artist + " - " : ""}${s.album}` : `${i + 1}번 빈 칸`}
                aria-pressed={sel === i}
                draggable={!!s}
                onClick={() => clickCell(i)}
                onDragStart={() => setDragFrom(i)}
                onDragOver={(e) => dragFrom !== null && e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); if (dragFrom !== null) swap(dragFrom, i); setDragFrom(null); }}
                onDragEnd={() => setDragFrom(null)}
              />
            );
          })}
        </div>
        {status.length > 0 && <p className="aym-muted" style={{ margin: "8px 0 0", fontSize: "0.82rem" }}>{status.join(" · ")}</p>}

        {sel !== null && (
          <div style={{ ...BOX, marginTop: 12 }}>
            <p style={{ margin: "0 0 8px", fontSize: "0.9rem", fontWeight: 700 }}>
              {sel + 1}번 칸{selSlot ? ` · ${selSlot.artist ? selSlot.artist + " - " : ""}${selSlot.album}` : " · 비어 있어요"}
              {selSlot && !selSlot.found && <span className="aym-muted" style={{ fontWeight: 400 }}> — 이 칸은 앨범을 찾지 못했어요</span>}
              {selSlot && selSlot.found && !selSlot.cover_url && <span className="aym-muted" style={{ fontWeight: 400 }}> — 커버가 없어요</span>}
            </p>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button onClick={() => swap(sel, sel - 1)} disabled={sel === 0 || !selSlot} style={SMALL_BTN} aria-label="앞으로">◀</button>
              <button onClick={() => swap(sel, sel + 1)} disabled={sel >= n - 1 || !selSlot} style={SMALL_BTN} aria-label="뒤로">▶</button>
              <button onClick={() => setSwapArmed((v) => !v)} aria-pressed={swapArmed} disabled={!selSlot} style={{ ...SMALL_BTN, fontWeight: swapArmed ? 800 : 400 }}>{swapArmed ? "맞바꿀 칸을 누르세요" : "↔ 맞바꾸기"}</button>
              <button onClick={() => setPicking(picking === sel ? null : sel)} style={SMALL_BTN}>{selSlot ? "바꾸기" : "앨범 넣기"}</button>
              {selSlot && <button onClick={() => setCoverEdit({ index: sel, target: { kind: "album", artist: selSlot.artist ?? "", album: selSlot.album, label: `${selSlot.album}${selSlot.artist ? " — " + selSlot.artist : ""}` } })} disabled={!selSlot.artist} style={SMALL_BTN}>커버 지정</button>}
              {selSlot && <button onClick={() => openDetail({ kind: "album", name: selSlot.album, artist: selSlot.artist })} disabled={!selSlot.found} style={SMALL_BTN}>상세</button>}
              {selSlot && <button onClick={() => clearCell(sel)} style={SMALL_BTN}>비우기</button>}
            </div>
            {picking === sel && (
              <div style={{ marginTop: 10 }}>
                <Finder kind="albums" placeholder="들은 앨범 이름 검색" onPick={(h) => putAlbum(sel, h)} onClose={() => setPicking(null)} />
              </div>
            )}
          </div>
        )}
        {!sel && sel !== 0 && <p className="aym-muted" style={{ margin: "8px 0 0", fontSize: "0.8rem" }}>칸을 누르면 순서를 바꾸거나 앨범·커버를 바꿀 수 있어요. 끌어서 놓아도 돼요.</p>}
      </div>

      {/* 설정 패널: 프리셋 → 칸 수 → 이름 순서 */}
      <aside className="tp-side">
        <div style={BOX}>
          <Field label="프리셋">
            <Seg value={doc.preset.id} label="프리셋" onChange={(id) => changePreset({ id })}
              options={[["top", "톱 앨범"], ["genre", "장르"], ["decade", "연대"], ["artist", "아티스트"]]} />
          </Field>

          <div style={{ marginTop: 12 }}>
            <Field label="정렬">
              <Seg value={doc.preset.metric} label="정렬" onChange={(metric) => changePreset({ metric })} options={[["plays", "재생 수"], ["time", "오래 들은 순"]]} />
            </Field>
          </div>

          <div style={{ marginTop: 12 }}>
            <Field label="기간">
              <Seg value={doc.preset.period === "year" ? (doc.preset.year === currentYear() ? "this" : doc.preset.year === currentYear() - 1 ? "last" : "year") : doc.preset.period} label="기간"
                onChange={(v) => {
                  if (v === "this") changePreset({ period: "year", year: currentYear() });
                  else if (v === "last") changePreset({ period: "year", year: currentYear() - 1 });
                  else if (v === "year") return;
                  else if (v === "custom") setDoc((d) => ({ ...d, preset: { ...d.preset, period: "custom" } }));
                  else changePreset({ period: v as PeriodMode });
                }}
                options={[["all", "전체"], ...(hasThis ? [["this", "올해"]] : []), ...(hasLast ? [["last", "작년"]] : []), ["global", "현재 기간"], ["custom", "직접"]] as [string, string][]} />
            </Field>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 6 }}>
              <select value={doc.preset.period === "year" ? doc.preset.year : ""} onChange={(e) => e.target.value && changePreset({ period: "year", year: Number(e.target.value) })} aria-label="연도 선택" style={{ padding: "0.25rem 0.5rem" }}>
                <option value="">연도…</option>
                {years.map((y) => <option key={y} value={y}>{y}년</option>)}
              </select>
              {doc.preset.period === "global" && <span className="aym-muted" style={{ fontSize: "0.8rem" }}>{range.label}</span>}
            </div>
            {doc.preset.period === "custom" && (
              <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", marginTop: 6 }}>
                <input type="date" value={doc.preset.start} onChange={(e) => setDoc((d) => ({ ...d, preset: { ...d.preset, start: e.target.value } }))} aria-label="시작일" min={dateMin} max={dateMax} />
                <span>~</span>
                <input type="date" value={doc.preset.end} onChange={(e) => setDoc((d) => ({ ...d, preset: { ...d.preset, end: e.target.value } }))} aria-label="종료일" min={dateMin} max={dateMax} />
                <button onClick={() => fill(doc.preset, n)} style={SMALL_BTN} disabled={busy}>적용</button>
              </div>
            )}
          </div>

          {doc.preset.id === "genre" && (
            <div style={{ marginTop: 12 }}>
              <Field label="장르">
                <select value={doc.preset.genre} onChange={(e) => changePreset({ genre: e.target.value })} style={{ width: "100%" }}>
                  <option value="">장르 고르기…</option>
                  {(info?.genres ?? []).map((g) => <option key={g.name} value={g.name}>{g.name} · 앨범 {g.albums}</option>)}
                </select>
              </Field>
            </div>
          )}
          {doc.preset.id === "decade" && (
            <div style={{ marginTop: 12 }}>
              <Field label="연대 (앨범 발매 연도)">
                <Seg value={doc.preset.decade} label="연대" onChange={(decade) => changePreset({ decade })} options={(info?.decades ?? []).map((d) => [d.decade, d.label] as [number, string])} />
              </Field>
            </div>
          )}
          {doc.preset.id === "artist" && (
            <div style={{ marginTop: 12 }}>
              <Field label={doc.preset.artist ? `아티스트: ${doc.preset.artist}` : "아티스트"}>
                <Finder kind="artists" placeholder="들은 아티스트 검색" onPick={(h) => changePreset({ artist: h.name })} />
              </Field>
            </div>
          )}

          {pending && (
            <div style={{ marginTop: 12, padding: "10px 12px", borderRadius: 10, background: "var(--surface-2)" }}>
              <p style={{ margin: "0 0 8px", fontSize: "0.85rem" }}>직접 바꾼(고정한) {pinnedCount}칸이 있어요.</p>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button onClick={() => applyCands(pending.resp, pending.preset, true)} style={SMALL_BTN}>고정 칸은 그대로</button>
                <button onClick={() => applyCands(pending.resp, pending.preset, false)} style={SMALL_BTN}>모두 새로</button>
                <button onClick={() => setPending(null)} style={SMALL_BTN}>취소</button>
              </div>
            </div>
          )}
          <div style={{ marginTop: 12 }}>
            <button onClick={() => fill(doc.preset, n)} disabled={busy || !presetReady(doc.preset)} style={SMALL_BTN}>{busy ? "불러오는 중…" : "다시 채우기"}</button>
          </div>
        </div>

        <div style={BOX}>
          <Field label="칸 수">
            <Seg value={doc.cols === doc.rows && SIZES.includes(doc.cols) ? doc.cols : null} label="칸 수" onChange={(v) => changeSize(v, v)} options={SIZES.map((s) => [s, `${s}×${s}`] as [number, string])} />
            <div style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 8 }}>
              <input type="number" min={1} max={MAX_N} value={doc.cols} onChange={(e) => changeSize(Number(e.target.value), doc.rows)} aria-label="열 수" style={{ width: 64 }} />
              <span>×</span>
              <input type="number" min={1} max={MAX_N} value={doc.rows} onChange={(e) => changeSize(doc.cols, Number(e.target.value))} aria-label="행 수" style={{ width: 64 }} />
              <span className="aym-muted" style={{ fontSize: "0.8rem" }}>열 × 행 (1~{MAX_N})</span>
            </div>
          </Field>
        </div>

        <div style={BOX}>
          <Field label="이름 표시">
            <Seg value={o.names ? "on" : "off"} label="이름 표시" onChange={(v) => setOpt({ names: v === "on" })} options={[["off", "끔"], ["on", "켬"]]} />
          </Field>
          {o.names && (
            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 10, fontSize: "0.88rem" }}>
              {([["artist", "아티스트"], ["album", "앨범"], ["rank", "번호"]] as const).map(([k, text]) => (
                <label key={k} style={{ display: "flex", gap: 5, alignItems: "center" }}>
                  <input type="checkbox" checked={o[k]} onChange={(e) => setOpt({ [k]: e.target.checked })} /> {text}
                </label>
              ))}
              {!namesOn(o) && <span className="aym-muted" style={{ fontSize: "0.8rem" }}>아티스트나 앨범 중 하나는 켜야 이름이 나와요</span>}
            </div>
          )}

          <button onClick={() => setAdvanced((v) => !v)} aria-expanded={advanced} style={{ ...SMALL_BTN, marginTop: 12, background: "transparent", padding: "0.2rem 0" }}>{advanced ? "▾" : "▸"} 고급</button>
          {advanced && (
            <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
              <Field label="배경"><Seg value={o.bg} label="배경" onChange={(bg) => setOpt({ bg })} options={[["black", "검정"], ["white", "흰색"]]} /></Field>
              <Field label={`칸 간격 (칸 크기의 ${o.gap}%)`}>
                <Seg value={GAP_PRESETS.some(([v]) => v === o.gap) ? o.gap : null} label="칸 간격" onChange={(gap) => setOpt({ gap })} options={GAP_PRESETS.map(([v, text]) => [v, text] as [number, string])} />
                <input type="range" min={0} max={GAP_MAX} step={0.1} value={o.gap} onChange={(e) => setOpt({ gap: Number(e.target.value) })} aria-label="칸 간격 직접 설정" style={{ width: "100%", marginTop: 8 }} />
              </Field>
              {namesOn(o) && (
                <Field label={`이름 글자 크기 (${o.font === 100 ? "자동" : `자동의 ${o.font}%`})`}>
                  <input type="range" min={FONT_MIN} max={FONT_MAX} step={5} value={o.font} onChange={(e) => setOpt({ font: Number(e.target.value) })} aria-label="이름 글자 크기" style={{ width: "calc(100% - 64px)" }} />
                  <button onClick={() => setOpt({ font: 100 })} disabled={o.font === 100} style={{ ...SMALL_BTN, marginLeft: 8 }}>자동</button>
                </Field>
              )}
              <Field label="저장 크기 (칸 하나)"><Seg value={o.cell} label="칸 크기" onChange={(cell) => setOpt({ cell })} options={[[200, "200px"], [300, "300px"], [400, "400px"]]} /></Field>
              <Field label="제목 줄 (기본은 끔)">
                <input type="text" value={o.title} maxLength={80} placeholder="제목 문구" onChange={(e) => setOpt({ title: e.target.value })} style={{ width: "100%", marginBottom: 6 }} />
                <div style={{ display: "flex", gap: 12, flexWrap: "wrap", fontSize: "0.85rem" }}>
                  {([["show_title", "제목"], ["show_user", "이름"], ["show_period", "기간"], ["show_logo", "로고"]] as const).map(([k, text]) => (
                    <label key={k} style={{ display: "flex", gap: 5, alignItems: "center" }}>
                      <input type="checkbox" checked={o[k]} onChange={(e) => setOpt({ [k]: e.target.checked })} /> {text}
                    </label>
                  ))}
                </div>
              </Field>
            </div>
          )}
        </div>

        <div style={BOX}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button onClick={savePng} disabled={exporting || filled === 0} style={{ ...SMALL_BTN, fontWeight: 700 }}>{exporting ? "만드는 중…" : "PNG 저장"}</button>
            {canCopy && <button onClick={copyPng} disabled={exporting || filled === 0} style={SMALL_BTN}>복사</button>}
          </div>
          {msg && <p style={{ margin: "10px 0 0", fontSize: "0.85rem", color: "var(--text-2)" }} role="status">{msg}</p>}
        </div>

        <div style={BOX}>
          <Field label={doc.id ? "저장한 탑스터 (편집 중)" : "저장"}>
            <div style={{ display: "flex", gap: 6 }}>
              <input type="text" value={doc.name} maxLength={60} placeholder="이름" onChange={(e) => setDoc((d) => ({ ...d, name: e.target.value }))} style={{ flex: 1, minWidth: 0 }} />
              <button onClick={() => save(false)} style={SMALL_BTN}>{doc.id ? "덮어쓰기" : "저장"}</button>
            </div>
            <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
              {doc.id && <button onClick={() => save(true)} style={SMALL_BTN}>새 이름으로 저장</button>}
              <button onClick={startNew} style={SMALL_BTN}>새로 시작</button>
            </div>
          </Field>
          {saved.length > 0 && (
            <div style={{ marginTop: 12 }}>
              {saved.map((s) => (
                <div key={s.id} style={{ display: "flex", gap: 6, alignItems: "center", padding: "5px 0", borderTop: "1px solid var(--line)" }}>
                  <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: doc.id === s.id ? 800 : 400 }}>
                    {s.name} <span className="aym-muted" style={{ fontSize: "0.78rem" }}>{s.cols}×{s.rows}</span>
                  </span>
                  <button onClick={() => load(s.id)} style={SMALL_BTN}>불러오기</button>
                  <button onClick={() => duplicate(s)} style={SMALL_BTN} aria-label={`${s.name} 복제`}>복제</button>
                  <button onClick={() => remove(s)} style={SMALL_BTN} aria-label={`${s.name} 삭제`}>삭제</button>
                </div>
              ))}
            </div>
          )}
        </div>
      </aside>

      {coverEdit && (
        <CoverEditor
          target={coverEdit.target}
          onClose={() => setCoverEdit(null)}
          onSaved={() => {
            invalidateCover("album", coverEdit.target.artist, coverEdit.target.album);
            t.refresh([coverEdit.index]);
          }}
        />
      )}
    </div>
  );
}

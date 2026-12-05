import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal, flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { getFontEmbedCSS, toPng } from "html-to-image";
import { BASE_URL } from "./config";
import { hashToTarget, useDetail, type DetailTarget } from "./detail";
import { currentYear, useTimeZone } from "./tz";
import { dominantColor } from "./coverColor";
import { longDate } from "./format";
import { Num, StaticMotion, stagger } from "./motion";
import { crossedMilestones } from "./milestoneRules";
import { ShareButton, cover, coverUrl, imageSrc } from "./Share";
import { makeZip } from "./zip";
import { musicKey, previewUrl, readMusicOn, saveMusicOn, useReplayMusic, warmMusic, type Music } from "./replayMusic";

// 연말 리플레이 스토리: 한 해의 기록을 전체 화면 슬라이드로 넘겨 본다 (인스타그램 스토리·Apple Music 리플레이식: 한 색 배경 · 큰 문장 · 아래에 번지는 아트워크).
// 마지막 장에서 모든 슬라이드를 1080x1920 PNG 로 한 번에 저장(ZIP)할 수 있다.
// 탭/클릭으로 앞뒤 이동, 자동으로 넘어가고, 누르고 있으면 멈춘다. 문장·수치는 모두 받아 온 기록에서 규칙으로 계산한다 (AI 없음).

const SLIDE_MS = 6500;

type Cat3 = "artist" | "album" | "track";
type Top = { name: string; artist: string | null; album?: string | null; count: number; seconds?: number };
type TimeSummary = { total_seconds: number; coverage: number; days: number; active_days: number; avg_seconds_per_day: number; busiest_day: { date: string; seconds: number; plays: number } | null };
type Stats = { total_scrobbles: number; unique_tracks: number; unique_artists: number; unique_albums: number; first_scrobble: string | null; last_scrobble: string | null };
type Monthly = { months: string[]; counts: number[] };
type Detail = { seconds: number; peak: { month: string; count: number } | null; topTrack: { name: string; count: number } | null };   // 1위 항목의 들은 시간 · 가장 많이 들은 달 · (앨범이면) 가장 반복해서 들은 곡
type Leader = { month: string; name: string; count: number; seconds: number };
type AllTime = { name: string; plays: number; yearPlays: number | null; yearRank: number | null };                                      // 역대 1위 아티스트와 그 해의 성적
type Achievement = { label: string; unit: string; highest: number; count: number };                                                  // 그 해에 넘은 이정표 (종류별 가장 큰 값과 개수)
type Data = {
  time: TimeSummary | null;
  stats: Stats | null;
  top: Record<Cat3, Top[]>;
  lists: Record<Cat3, Top[]>;              // 1~10위 (들은 시간 포함, 재생 횟수 순)
  musicPool: Top[];                        // 배경 음악 후보: 올해 많이 들은 노래 40곡 (한 번 나온 곡은 다시 안 쓰므로 넉넉히)
  timeTop: Record<Cat3, Top[]>;            // 들은 시간 순 (Apple 처럼 시간으로 본 1위를 같이 보여 주려고)
  details: Partial<Record<Cat3, Detail>>;
  leaders: Leader[];                       // 달마다 1위 아티스트
  allTime: AllTime | null;
  achievements: Achievement[];
  months: Monthly | null;
  hours: number[] | null;
  tags: { tag: string; score: number }[];
  newCounts: { artist: number; album: number; track: number } | null;   // 그 해에 "처음" 들은 수 (전체 기간 기준)
  newArtistsByMonth: number[] | null;      // 그 해 1~12월에 처음 만난 아티스트 수
  isFirstYear: boolean;
};
type Slide = { key: string; tint: string; node: ReactNode; art?: ReactNode; plainArt?: boolean; musics?: Music[] };       // musics = 이 슬라이드의 아티스트·앨범·곡과 관련된 배경 곡 후보 (먼저 나온 것 우선)

const pct = (n: number, total: number) => (total > 0 ? Math.round((n / total) * 1000) / 10 : 0);
const hourKo = (h: number) => (h === 0 ? "자정" : h === 12 ? "정오" : `${h < 12 ? "오전" : "오후"} ${h % 12}시`);
const nf = (n: number) => Math.round(n).toLocaleString();
const mins = (sec: number) => Math.round(sec / 60);
const minText = (sec: number) => `${nf(mins(sec))}분`;
const monthKo = (m: string) => `${Number(m.slice(5))}월`;

const q = (year: number) => `start=${year}-01-01&end=${year}-12-31`;
const getJson = <T,>(path: string): Promise<T | null> =>
  fetch(`${BASE_URL}${path}`)
    .then((r) => r.json())
    .then((d) => (d && !d.error ? (d as T) : null))
    .catch(() => null);

const enc = encodeURIComponent;
const peakOf = (m?: Monthly): Detail["peak"] => {
  if (!m || m.counts.length === 0) return null;
  const i = m.counts.indexOf(Math.max(...m.counts));
  return { month: m.months[i], count: m.counts[i] };
};

async function loadYear(year: number): Promise<Data> {
  const r = q(year);
  const top = (c: string, metric: string, limit: number) => getJson<{ results: Top[] }>(`/api/music/top?category=${c}&limit=${limit}&metric=${metric}&${r}`).then((d) => d?.results ?? []);
  const list = (c: string) => getJson<{ items: Top[] }>(`/api/library/list?category=${c}&limit=10&with_seconds=true&${r}`).then((d) => d?.items ?? []);
  const [time, stats, artist, album, track, lA, lB, lT, pool, tA, tB, tT, months, hoursApi, tags, disc, leaders, allTimeTop, prevStats, endStats, prevTime, endTime] = await Promise.all([
    getJson<TimeSummary>(`/api/time/summary?${r}`),
    getJson<Stats>(`/api/stats?${r}`),
    top("artist", "plays", 5),
    top("album", "plays", 5),
    top("track", "plays", 5),
    list("artist"),
    list("album"),
    list("track"),
    top("track", "plays", 40),
    top("artist", "time", 3),
    top("album", "time", 3),
    top("track", "time", 3),
    getJson<Monthly>(`/api/listening/monthly?${r}`),
    getJson<{ counts: number[] }>(`/api/listening/hourly?${r}`),
    getJson<{ tags: { tag: string; score: number }[] }>(`/api/taste/tag-distribution?${r}`),
    // 범위를 주면 "그 해에 들은 전부"가 나오므로, "처음 들은 수"는 전체 기간 월별 신규 수를 연도별로 합친다
    getJson<Record<Cat3, Monthly>>(`/api/discovery/summary`),
    getJson<{ leaders: Leader[] }>(`/api/overview/monthly-leaders?${r}`),
    getJson<{ results: Top[] }>(`/api/music/top?category=artist&limit=1&metric=plays`),          // 역대(전체 기간) 1위 아티스트
    // 그 해에 넘은 이정표: 지난해 말과 올해 말의 누적 값을 비교한다 (기록이 없던 때는 0)
    getJson<Stats>(`/api/stats?end=${year - 1}-12-31`),
    getJson<Stats>(`/api/stats?end=${year}-12-31`),
    getJson<TimeSummary>(`/api/time/summary?end=${year - 1}-12-31`),
    getJson<TimeSummary>(`/api/time/summary?end=${year}-12-31`),
  ]);

  // 1위 항목의 속사정과, 역대 1위가 이 해에 어땠는지 (1위가 정해진 뒤에야 물을 수 있다)
  const detail = async (k: Cat3, first?: Top): Promise<Detail | null> => {
    if (!first) return null;
    const path =
      k === "artist" ? `/api/library/artist?name=${enc(first.name)}&${r}`
      : k === "album" ? `/api/library/album?name=${enc(first.name)}&artist=${enc(first.artist ?? "")}&${r}`
      : `/api/library/track?name=${enc(first.name)}&artist=${enc(first.artist ?? "")}&limit=1&${r}`;
    const d = await getJson<{ seconds: number; monthly?: Monthly; tracks?: { name: string; count: number }[] }>(path);
    if (!d) return null;
    return { seconds: d.seconds ?? 0, peak: peakOf(d.monthly), topTrack: k === "album" && d.tracks?.[0] ? { name: d.tracks[0].name, count: d.tracks[0].count } : null };
  };
  const at = allTimeTop?.results?.[0];
  const [dA, dB, dT, atYear] = await Promise.all([
    detail("artist", artist[0]),
    detail("album", album[0]),
    detail("track", track[0]),
    at ? getJson<{ scrobbles: number; rank?: { plays: number | null } }>(`/api/library/artist?name=${enc(at.name)}&${r}`) : Promise.resolve(null),
  ]);

  let newCounts: Data["newCounts"] = null;
  let newArtistsByMonth: number[] | null = null;
  let isFirstYear = false;
  if (disc) {
    const sum = (k: Cat3) => disc[k].months.reduce((a, m, i) => a + (m.startsWith(String(year)) ? disc[k].counts[i] : 0), 0);
    newCounts = { artist: sum("artist"), album: sum("album"), track: sum("track") };
    newArtistsByMonth = Array.from({ length: 12 }, (_, m) => {
      const i = disc.artist.months.indexOf(`${year}-${String(m + 1).padStart(2, "0")}`);
      return i >= 0 ? disc.artist.counts[i] : 0;
    });
    isFirstYear = disc.track.months.length > 0 && disc.track.months[0].startsWith(String(year));
  }

  const n = (v?: number | null) => v ?? 0;
  const minsOf = (t: TimeSummary | null) => Math.floor(n(t?.total_seconds) / 60);
  const crossings = [
    { label: "스크로블", unit: "번", from: n(prevStats?.total_scrobbles), to: n(endStats?.total_scrobbles) },
    { label: "청취 시간", unit: "분", from: minsOf(prevTime), to: minsOf(endTime) },
    { label: "아티스트", unit: "명", from: n(prevStats?.unique_artists), to: n(endStats?.unique_artists) },
    { label: "앨범", unit: "개", from: n(prevStats?.unique_albums), to: n(endStats?.unique_albums) },
    { label: "곡", unit: "곡", from: n(prevStats?.unique_tracks), to: n(endStats?.unique_tracks) },
  ];
  const achievements = crossings.flatMap((c) => {
    const list = crossedMilestones(c.from, c.to);
    return list.length ? [{ label: c.label, unit: c.unit, highest: list[list.length - 1], count: list.length }] : [];
  });

  return {
    time, stats,
    top: { artist, album, track },
    lists: { artist: lA, album: lB, track: lT },
    musicPool: pool,
    timeTop: { artist: tA, album: tB, track: tT },
    details: { ...(dA ? { artist: dA } : {}), ...(dB ? { album: dB } : {}), ...(dT ? { track: dT } : {}) },
    leaders: leaders?.leaders ?? [],
    allTime: at ? { name: at.name, plays: at.count, yearPlays: atYear?.scrobbles ?? null, yearRank: atYear?.rank?.plays ?? null } : null,
    achievements,
    months, hours: hoursApi?.counts ?? null, tags: tags?.tags ?? [], newCounts, newArtistsByMonth, isFirstYear,
  };
}

// ── 슬라이드 공용 조각 ──────────────────────────────────────────────

function Rise({ i, children, style }: { i: number; children: ReactNode; style?: CSSProperties }) {
  return (
    <div className="aym-rise" style={{ ...stagger(i, 130, 900), ...style }}>
      {children}
    </div>
  );
}

// 배경색은 너무 밝으면 흰 글씨가 안 보이므로 밝기를 눌러 준다 (회색 사진이 하얗게 뜨는 것도 막는다)
const TINT_FALLBACK: Record<Cat3, string> = { artist: "#7a5fd6", album: "#2f9a8a", track: "#3a7bd5" };
const calm = (c: string, fallback: string) => {
  const m = /hsl\((\d+(?:\.\d+)?) (\d+)% (\d+)%\)/.exec(c);
  if (!m) return c;
  if (Number(m[2]) < 20) return fallback;     // 흰색·회색 표지는 색이 없으니 기본색으로
  return `hsl(${m[1]} ${Math.min(Number(m[2]), 72)}% ${Math.min(Number(m[3]), 46)}%)`;
};

// 이미지로 저장할 때 쓰는 표지: 서버에서 직접 내려받아 data: 주소로 바꿔 둔다. 저장 라이브러리가 나중에 네트워크로 다시 받다가
// 실패해 빈칸이 되는 일이 없도록, 받는 것을 우리가 먼저(최대 3번) 확인한다.
const dataMemo = new Map<string, Promise<string | null>>();
function toDataUrl(src: string): Promise<string | null> {
  let p = dataMemo.get(src);
  if (!p) {
    p = (async () => {
      for (let i = 0; i < 3; i++) {
        try {
          const r = await fetch(src);
          if (!r.ok) throw new Error(String(r.status));
          const blob = await r.blob();
          if (!blob.size) throw new Error("empty");
          return await new Promise<string>((ok, bad) => {
            const fr = new FileReader();
            fr.onload = () => ok(fr.result as string);
            fr.onerror = () => bad(fr.error);
            fr.readAsDataURL(blob);
          });
        } catch {
          await new Promise((r) => setTimeout(r, 400 * (i + 1)));
        }
      }
      return null;
    })();
    dataMemo.set(src, p);
    p.then((v) => v === null && dataMemo.delete(src));     // 실패는 기억하지 않는다
  }
  return p;
}

// 커버 주소 (undefined = 불러오는 중, null = 없음). 불러오는 동안은 data-pending 표시를 남겨서, 이미지로 저장할 때 다 뜰 때까지 기다린다.
// 저장용(StaticMotion)일 때는 data: 주소를 준다. 끝내 못 받으면 원래 주소(data: 가 아님)를 줘서 저장 쪽이 실패로 알아챈다.
function useCoverSrc(kind: "artist" | "album", artist: string | null, album?: string | null) {
  const forExport = useContext(StaticMotion);
  const [src, setSrc] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let cancelled = false;
    setSrc(undefined);
    if (forExport) {
      (async () => {
        const url = await coverUrl(kind, artist, album);
        if (!url) return !cancelled && setSrc(null);
        const direct = imageSrc(url);
        const data = await toDataUrl(direct);
        if (!cancelled) setSrc(data ?? direct);
      })();
    } else {
      (kind === "artist" ? cover("artist", artist) : cover("album", artist, album)).then((img) => !cancelled && setSrc(img?.src ?? null));
    }
    return () => {
      cancelled = true;
    };
  }, [kind, artist, album, forExport]);
  return src;
}

// 슬라이드 아래쪽에 크게 깔리는 아트워크 (CSS 마스크로 위쪽이 배경에 녹아든다)
function StoryArt({ kind, artist, album }: { kind: "artist" | "album"; artist: string | null; album?: string | null }) {
  const src = useCoverSrc(kind, artist, album);
  if (src === undefined) return <i data-pending="1" />;
  return src ? <img src={src} alt="" crossOrigin="anonymous" /> : null;
}

// 문장 속에 끼는 작은 커버 ("총 [사진] 842명 중 1위")
// keep: 사진이 없어도 같은 크기의 빈 칸(이름 첫 글자)을 남긴다 — 줄 맞춤이 필요한 목록용
function Thumb({ kind, artist, album, em = 1.15, keep = false }: { kind: "artist" | "album"; artist: string | null; album?: string | null; em?: number; keep?: boolean }) {
  const src = useCoverSrc(kind, artist, album);
  const style = { width: `${em}em`, height: `${em}em` };
  const round = kind === "artist" ? " round" : "";
  if (src === undefined) return <span data-pending="1" className={`aym-story-thumb${round}`} style={style} />;
  if (src === null && keep) {
    return (
      <span className={`aym-story-thumb${round}`} style={{ ...style, display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: "inherit" }}>
        <span style={{ fontSize: "0.5em", fontWeight: 800, color: "rgba(255,255,255,0.85)" }}>{Array.from(artist ?? "?")[0]}</span>
      </span>
    );
  }
  return src ? <img className={`aym-story-thumb${kind === "artist" ? " round" : ""}`} style={style} src={src} alt="" crossOrigin="anonymous" /> : null;
}

function Bars({ values, hi, labels }: { values: number[]; hi: number; labels: [string, string, string?] }) {
  const max = Math.max(...values, 1);
  return (
    <div style={{ marginTop: "7cqw" }}>
      <div style={{ display: "flex", alignItems: "flex-end", gap: "1cqw", height: "26cqw" }}>
        {values.map((v, i) => (
          <i
            key={i}
            className="aym-spark"
            style={{ flex: 1, height: `${Math.max(3, (v / max) * 100)}%`, borderRadius: "1.2cqw 1.2cqw 0.5cqw 0.5cqw", background: i === hi ? "#fff" : "rgba(255,255,255,0.32)", animationDelay: `${300 + i * 45}ms` }}
          />
        ))}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "3cqw", color: "rgba(255,255,255,0.7)", marginTop: "1.5cqw" }}>
        <span>{labels[0]}</span>
        {labels[2] && <span>{labels[2]}</span>}
        <span>{labels[1]}</span>
      </div>
    </div>
  );
}

// 아래쪽을 채우는 그림 1: 월별 새로 만난 아티스트 (가장 많은 달은 흰색으로 숫자와 함께)
function NewByMonth({ values }: { values: number[] }) {
  const max = Math.max(...values, 1);
  const hi = values.indexOf(Math.max(...values));
  return (
    <div style={{ width: "86cqw", marginBottom: "12cqw" }}>
      <div style={{ fontSize: "3.4cqw", fontWeight: 700, color: "rgba(255,255,255,0.8)", marginBottom: "3cqw" }}>월별로 처음 만난 아티스트</div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: "1.6cqw", height: "56cqw" }}>
        {values.map((v, i) => (
          <div key={i} style={{ flex: 1, height: "100%", display: "flex", flexDirection: "column", justifyContent: "flex-end", alignItems: "center" }}>
            {i === hi && v > 0 && <span style={{ fontSize: "3.4cqw", fontWeight: 900, marginBottom: "1cqw" }}>{v}</span>}
            <i className="aym-spark" style={{ width: "100%", height: `${Math.max(2, (v / max) * 88)}%`, borderRadius: "1.6cqw 1.6cqw 0.6cqw 0.6cqw", background: i === hi ? "#fff" : "rgba(255,255,255,0.34)", animationDelay: `${300 + i * 55}ms` }} />
          </div>
        ))}
      </div>
      <div style={{ display: "flex", gap: "1.6cqw", marginTop: "2cqw" }}>
        {values.map((_, i) => (
          <span key={i} style={{ flex: 1, textAlign: "center", fontSize: "2.8cqw", fontWeight: 600, color: "rgba(255,255,255,0.75)" }}>{i + 1}</span>
        ))}
      </div>
    </div>
  );
}

// 아래쪽을 채우는 그림 2: 가장 많이 들은 날의 날짜를 큰 숫자 하나로 (카드·색 없이 글자만)
function CalendarArt({ date, plays, seconds }: { date: string; plays: number; seconds: number }) {
  const [y, m, d] = date.split("-").map(Number);
  const wd = ["일", "월", "화", "수", "목", "금", "토"][new Date(y, m - 1, d).getDay()];
  return (
    <div className="aym-tab" style={{ animationDelay: "300ms", width: "100%", padding: "0 7cqw 14cqw", boxSizing: "border-box" }}>
      <div style={{ fontSize: "3.8cqw", fontWeight: 600, color: "rgba(255,255,255,0.75)" }}>{y}년 {m}월 · {wd}요일</div>
      <div style={{ fontSize: "62cqw", fontWeight: 900, lineHeight: 0.95, letterSpacing: "-0.04em", margin: "1cqw 0 4cqw -1cqw" }}>{d}</div>
      <div style={{ height: "0.4cqw", background: "rgba(255,255,255,0.45)", marginBottom: "3.4cqw" }} />
      <div style={{ fontSize: "4cqw", fontWeight: 700 }}>{nf(plays)}번 · {nf(mins(seconds))}분</div>
    </div>
  );
}

// 이정표: 올해 넘은 최종 기록을 날짜 슬라이드처럼 큰 숫자로 (카드·색 없이 글자와 얇은 줄만)
function MilestoneList({ items }: { items: Achievement[] }) {
  return (
    <div style={{ width: "100%", padding: "0 7cqw 12cqw", boxSizing: "border-box" }}>
      {items.map((a, i) => (
        <div key={a.label} className="aym-tab" style={{ animationDelay: `${250 + i * 130}ms`, borderTop: "0.4cqw solid rgba(255,255,255,0.35)", padding: "2.6cqw 0 3cqw", display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: "3cqw" }}>
          <span style={{ fontSize: "13cqw", fontWeight: 900, letterSpacing: "-0.03em", lineHeight: 1.05 }}>{nf(a.highest)}<span style={{ fontSize: "5.4cqw", fontWeight: 800, marginLeft: "1cqw", letterSpacing: 0 }}>{a.unit}</span></span>
          <span style={{ fontSize: "3.6cqw", fontWeight: 600, color: "rgba(255,255,255,0.75)", textAlign: "right", whiteSpace: "nowrap" }}>{a.label}{a.count > 1 ? ` · 이정표 ${a.count}개` : ""}</span>
        </div>
      ))}
    </div>
  );
}

// 한 장의 모양: 맨 위 "Replay ’26" 헤더 → 위쪽 절반의 문장 → 아래쪽 아트워크. 화면과 이미지 저장이 같은 컴포넌트를 쓴다.
function SlideView({ slide, year }: { slide: Slide; year: number }) {
  return (
    <div className="aym-story-slide" style={{ ["--tint" as string]: slide.tint }}>
      <div className="aym-story-head">
        <span>Replay ’{String(year).slice(2)}</span>
        <span className="aym-story-brand">
          <img src="/icon-192.png" alt="" />
          Analyse Your Music
        </span>
      </div>
      <div className="aym-story-body">{slide.node}</div>
      {slide.art && <div className={`aym-story-art${slide.plainArt ? " plain" : ""}`}>{slide.art}</div>}
    </div>
  );
}

// 이름·커버를 눌러 공용 상세(서랍)를 연다. 슬라이드 넘김과 겹치지 않게 눌러도 이전/다음으로 번지지 않고, 서랍이 열려 있는 동안은 슬라이드가 멈춘다.
// 이미지로 저장할 때(StaticMotion)는 눌리는 요소가 아니라 그냥 글자·그림으로 그린다. plain: 밑줄 없이 눌림 표시(손가락 커서)만 — 목록 줄·커버처럼 이미 눌러 볼 모양인 곳용.
const StoryOpen = createContext<(t: DetailTarget) => void>(() => {});

function L({ to, as: Tag = "span", plain = false, className, style, children }: { to: DetailTarget; as?: "span" | "div" | "li"; plain?: boolean; className?: string; style?: CSSProperties; children: ReactNode }) {
  const isStatic = useContext(StaticMotion);
  const open = useContext(StoryOpen);
  if (isStatic) return <Tag className={className} style={style}>{children}</Tag>;
  const go = () => open(to);
  return (
    <Tag
      role="button"
      tabIndex={0}
      title="상세 보기"
      className={className}
      onClick={(e: React.MouseEvent) => {
        e.stopPropagation();                                   // 탭 영역(이전/다음)으로 번지지 않게
        go();
      }}
      onPointerDown={(e: React.PointerEvent) => e.stopPropagation()}
      onKeyDown={(e: React.KeyboardEvent) => {
        if (e.key === "Enter") {
          e.stopPropagation();
          go();
        }
      }}
      style={{ ...style, pointerEvents: "auto", cursor: "pointer", ...(plain ? null : { textDecoration: "underline dotted", textUnderlineOffset: "0.15em", textDecorationThickness: "0.1em" }) }}
    >
      {children}
    </Tag>
  );
}

const itemTo = (kind: Cat3, it: Top): DetailTarget =>
  kind === "artist" ? { kind: "artist", name: it.name } : kind === "album" ? { kind: "album", name: it.name, artist: it.artist } : { kind: "track", name: it.name, artist: it.artist, album: null };

// 이미지로 저장할 때는 조작 버튼을 그리지 않는다
function Actions({ children }: { children: ReactNode }) {
  const isStatic = useContext(StaticMotion);
  return isStatic ? null : <div className="aym-story-actions aym-no-export">{children}</div>;
}

// ── 슬라이드 목록을 데이터에서 만든다 ──────────────────────────────

const UNIT: Record<Cat3, string> = { artist: "명", album: "개", track: "곡" };
const sameItem = (a?: Top, b?: Top) => !!a && !!b && a.name === b.name && (a.artist ?? "") === (b.artist ?? "");
const TOP_TITLE: Record<Cat3, string> = { artist: "가장 많이 들은 아티스트", album: "가장 많이 들은 앨범", track: "가장 많이 들은 노래" };

// 1~10위 목록: 순위 · 표지 · 이름 · "N분 · N번 · 아티스트"
function listSlide(kind: Cat3, items: Top[], tint: string): Slide {
  return {
    key: `${kind}-top10`,
    tint,
    node: (
      <>
        <Rise i={0}><div className="aym-story-label">{TOP_TITLE[kind]} TOP {items.length}</div></Rise>
        <Rise i={1}>
          <ol className="aym-story-list">
            {items.map((it, i) => (
              <L as="li" plain to={itemTo(kind, it)} key={`${it.name}-${it.artist ?? ""}-${i}`}>
                <span className="r">{i + 1}</span>
                {kind === "artist" ? <Thumb kind="artist" artist={it.name} em={2.4} keep /> : <Thumb kind="album" artist={it.artist} album={kind === "album" ? it.name : it.album} em={2.4} keep />}
                <span className="t">
                  <b>{it.name}</b>
                  <span>{[it.seconds ? minText(it.seconds) : null, `${nf(it.count)}번`, kind === "artist" ? null : it.artist].filter(Boolean).join(" · ")}</span>
                </span>
              </L>
            ))}
          </ol>
        </Rise>
      </>
    ),
  };
}

// 1위 + 다음 순위 한 줄. 재생 횟수로 순위를 매기고, 들은 시간·맥락·속사정은 작은 줄로 붙인다.
function topSlide(kind: Cat3, items: Top[], total: number, uniq: number, detail: Detail | undefined, timeLeader: Top | undefined, tint: string): Slide {
  const first = items[0];
  const share = pct(first.count, total);
  const thumb = <L plain to={itemTo(kind, first)}>{kind === "artist" ? <Thumb kind="artist" artist={first.name} /> : <Thumb kind="album" artist={first.artist} album={kind === "album" ? first.name : first.album} />}</L>;
  const facts: ReactNode[] = [];
  if (kind === "album" && detail?.topTrack) facts.push(<>가장 반복해서 들은 곡 · <L to={{ kind: "track", name: detail.topTrack.name, artist: first.artist, album: first.name }}><b>{detail.topTrack.name}</b></L> ({detail.topTrack.count}번)</>);
  else if (kind === "artist" && detail?.peak) facts.push(<>가장 많이 들은 달 · <b>{monthKo(detail.peak.month)}</b> ({detail.peak.count}번)</>);
  if (kind === "track" && detail && detail.seconds > 0) facts.push(<>들은 시간 · <b>{minText(detail.seconds)}</b></>);
  // 들은 시간으로 본 1위가 다르면 알려 준다 (긴 곡을 듣는 항목은 횟수로는 묻힌다)
  if (timeLeader?.seconds && !sameItem(first, timeLeader)) facts.push(<>시간 기준 1위 · <L to={itemTo(kind, timeLeader)}><b>{timeLeader.name}</b></L> ({minText(timeLeader.seconds)})</>);
  if (items.length > 1) facts.push(<>{items.slice(1, 4).map((it, i) => <span key={i}>{i ? " · " : ""}{i + 2}위 <L to={itemTo(kind, it)}><b>{it.name}</b></L></span>)}</>);

  const lead = { artist: "1위를 차지한 아티스트는", album: "1위를 차지한 앨범은", track: "1위를 차지한 노래는" }[kind];
  const node = (
    <>
      <Rise i={0}><div className="aym-story-label">{TOP_TITLE[kind]}</div></Rise>
      <Rise i={1}>
        <div className="aym-story-text">
          총 {thumb} <b>{nf(uniq)}{UNIT[kind]}</b> 중 {lead}
        </div>
      </Rise>
      <Rise i={2}>
        <div className="aym-story-name">
          <L to={itemTo(kind, first)}>{first.name}</L>
          {kind !== "artist" && first.artist && <small><L to={{ kind: "artist", name: first.artist }}>{first.artist}</L></small>}
        </div>
      </Rise>
      <Rise i={3}>
        <div className="aym-story-text" style={{ fontSize: "5.4cqw" }}>
          {kind === "track" ? <>⏯ <b><Num value={first.count} />번</b> 재생했어요.{detail?.peak ? <> 📅 <b>{monthKo(detail.peak.month)}</b>에 가장 많이 들었어요.</> : null}</> : (
            <>{detail && detail.seconds > 0 ? <>⏱ <b><Num value={mins(detail.seconds)} />분</b> 동안, </> : null}<b><Num value={first.count} />번</b> 재생했어요 <span style={{ fontSize: "0.7em", fontWeight: 600, opacity: 0.8, whiteSpace: "nowrap" }}>(전체의 {share}%)</span></>
          )}
        </div>
      </Rise>
      <Rise i={4}>
        <div className="aym-story-facts">
          {facts.map((f, i) => (
            <div key={i}>{f}</div>
          ))}
        </div>
      </Rise>
    </>
  );
  const art = kind === "artist" ? <StoryArt kind="artist" artist={first.name} /> : <StoryArt kind="album" artist={first.artist} album={kind === "album" ? first.name : first.album} />;
  return { key: kind, tint, node, art };
}

function buildSlides(year: number, d: Data, tints: Record<string, string>, partial: boolean): Slide[] {
  const out: Slide[] = [];
  const total = d.stats?.total_scrobbles ?? 0;
  const topArtist = d.top.artist[0];

  // 1. 나의 올해: 총 들은 시간(분) · 하루 평균 · 스크로블
  if (d.time && d.stats && d.time.total_seconds > 0) {
    const days = Math.max(1, Math.round(d.time.total_seconds / 86400));
    out.push({
      key: "time",
      tint: "#6a54d6",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">나의 {year}{partial ? " (지금까지)" : ""}</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              ⏱ <b><Num value={mins(d.time.total_seconds)} />분</b> 동안 음악을 들었어요. 하루 평균 <b>{nf(mins(d.time.avg_seconds_per_day))}분</b>씩, 쉬지 않고 들으면 <b>약 {days}일</b>이에요.
              스크로블은 <b>{nf(d.stats.total_scrobbles)}번</b>이에요.
            </div>
          </Rise>
          {topArtist && (
            <Rise i={2}>
              <div className="aym-story-facts" style={{ fontSize: "4cqw", marginTop: "5cqw" }}>
                <div>가장 즐겨 찾은 아티스트</div>
                <div style={{ fontSize: "6cqw", fontWeight: 900, color: "#fff", whiteSpace: "normal" }}><L to={{ kind: "artist", name: topArtist.name }}>{topArtist.name}</L></div>
              </div>
            </Rise>
          )}
        </>
      ),
      art: topArtist ? <StoryArt kind="artist" artist={topArtist.name} /> : undefined,
    });
  }

  // 2~4. 가장 많이 들은 아티스트 / 앨범 / 노래
  const uniqOf: Record<Cat3, number> = { artist: d.stats?.unique_artists ?? 0, album: d.stats?.unique_albums ?? 0, track: d.stats?.unique_tracks ?? 0 };
  (["artist", "album", "track"] as const).forEach((k) => {
    const items = d.top[k];
    if (!items.length) return;
    out.push(topSlide(k, items, total, uniqOf[k], d.details[k], d.timeTop[k][0], tints[k] ?? TINT_FALLBACK[k]));
    if (d.lists[k].length >= 3) out.push(listSlide(k, d.lists[k], tints[k] ?? TINT_FALLBACK[k]));
  });

  // 5. 올해의 1위와 역대(전체 기간) 1위 아티스트 비교
  if (d.allTime && topArtist) {
    const a = d.allTime;
    const same = a.name === topArtist.name;
    out.push({
      key: "alltime",
      tint: tints.artist ?? TINT_FALLBACK.artist,
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">올해와 역대</div></Rise>
          <Rise i={1}><div className="aym-story-text">올해의 1위 아티스트는</div></Rise>
          <Rise i={2}><div className="aym-story-name"><L to={{ kind: "artist", name: topArtist.name }}>{topArtist.name}</L><small>{nf(topArtist.count)}번 들었어요</small></div></Rise>
          {same ? (
            <Rise i={3}><div className="aym-story-text" style={{ fontSize: "5.4cqw" }}>전체 기간으로 봐도 가장 많이 들은 아티스트예요.</div></Rise>
          ) : (
            <>
              <Rise i={3}><div className="aym-story-text" style={{ marginTop: "4cqw" }}>역대 1위 아티스트는</div></Rise>
              <Rise i={4}><div className="aym-story-name"><L to={{ kind: "artist", name: a.name }}>{a.name}</L><small>지금까지 총 {nf(a.plays)}번</small></div></Rise>
              <Rise i={5}>
                <div className="aym-story-text" style={{ fontSize: "5.4cqw" }}>
                  {a.yearPlays !== null ? <>올해는 {a.yearRank !== null ? <><b>{a.yearRank}위</b>, </> : null}<b>{nf(a.yearPlays)}번</b> 들었어요.</> : <>올해는 한 번도 안 들었어요.</>}
                </div>
              </Rise>
            </>
          )}
        </>
      ),
      art: <StoryArt kind="artist" artist={topArtist.name} />,
    });
  }

  // 6. 월별 1위 아티스트 (재생 횟수 기준)
  if (d.leaders.length >= 2) {
    const streaks: { name: string; len: number }[] = [];
    d.leaders.forEach((l, i) => {
      const last = streaks[streaks.length - 1];
      if (i > 0 && last && last.name === l.name) last.len++;
      else streaks.push({ name: l.name, len: 1 });
    });
    const bestLen = Math.max(...streaks.map((x) => x.len));
    const bestNames = [...new Set(streaks.filter((x) => x.len === bestLen).map((x) => x.name))];
    out.push({
      key: "leaders",
      tint: "#b9855d",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">월별 가장 많이 들은 아티스트</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text" style={{ fontSize: "4.6cqw" }}>
              {bestLen >= 2 ? <>가장 오래 1위를 지킨 건 <b>{bestNames.join(" · ")}</b>(<b>{bestNames.length > 1 ? "각 " : ""}{bestLen}개월 연속</b>)이에요.</> : <>달마다 1위가 바뀌었어요.</>}
            </div>
          </Rise>
          <Rise i={2}>
            <ol className="aym-story-rows" style={{ marginTop: "3cqw" }}>
              {d.leaders.map((l) => (
                <L as="li" plain to={{ kind: "artist", name: l.name }} key={l.month}>
                  <span className="m">{monthKo(l.month)}</span>
                  <Thumb kind="artist" artist={l.name} em={1.6} keep />
                  <span className="n" style={{ fontWeight: bestLen >= 2 && bestNames.includes(l.name) ? 900 : 600 }}>{l.name}</span>
                  <span className="c">{nf(l.count)}번</span>
                </L>
              ))}
            </ol>
          </Rise>
        </>
      ),
    });
  }

  // 7. 가장 몰입한 달
  if (d.months && d.months.counts.length >= 2) {
    const c = d.months.counts;
    const peak = c.indexOf(Math.max(...c));
    const active = c.filter((v) => v > 0);
    const avg = active.reduce((a, b) => a + b, 0) / Math.max(active.length, 1);
    const more = avg > 0 ? Math.round((c[peak] / avg - 1) * 100) : 0;
    out.push({
      key: "month",
      tint: "#2f8f80",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">가장 몰입한 달</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              <b>{monthKo(d.months.months[peak])}</b>에 가장 많이 들었어요. 📈 <b><Num value={c[peak]} />번</b>{more > 0 ? <>, 달 평균보다 <b>{more}%</b> 많아요.</> : <>이에요.</>}
            </div>
          </Rise>
          <Rise i={2}><Bars values={c} hi={peak} labels={[monthKo(d.months.months[0]), monthKo(d.months.months[c.length - 1])]} /></Rise>
        </>
      ),
    });
  }

  // 8. 청취 시간대
  if (d.hours && d.hours.length === 24) {
    const h = d.hours;
    const peak = h.indexOf(Math.max(...h));
    const sum = h.reduce((a, b) => a + b, 0) || 1;
    const bins = [
      { name: "새벽", persona: "올빼미형", share: h.slice(0, 6).reduce((a, b) => a + b, 0) / sum },
      { name: "오전", persona: "아침형", share: h.slice(6, 12).reduce((a, b) => a + b, 0) / sum },
      { name: "오후", persona: "낮형", share: h.slice(12, 18).reduce((a, b) => a + b, 0) / sum },
      { name: "저녁", persona: "저녁형", share: h.slice(18, 24).reduce((a, b) => a + b, 0) / sum },
    ];
    const top = bins.reduce((a, b) => (b.share > a.share ? b : a));
    out.push({
      key: "hour",
      tint: "#7a58c9",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">청취 시간대</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              🕘 가장 많이 들은 시간은 <b>{hourKo(peak)}</b>이에요. <b>{top.name}</b> 시간대가 전체의 <b>{Math.round(top.share * 100)}%</b>로, <b>{top.persona}</b> 리스너네요.
            </div>
          </Rise>
          <Rise i={2}><Bars values={h} hi={peak} labels={["0시", "23시", "12시"]} /></Rise>
        </>
      ),
    });
  }

  // 9. 가장 많이 들은 날
  if (d.time?.busiest_day) {
    const b = d.time.busiest_day;
    out.push({
      key: "day",
      tint: "#d9762f",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">가장 많이 들은 날</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              📅 <b>{longDate(b.date).replace(/^\d+년 /, "")}</b>에 가장 많이 들었어요. 이날은 ⏱ <b>{nf(mins(b.seconds))}분</b> 동안 <b>{nf(b.plays)}번</b>을 재생했어요.
            </div>
          </Rise>
        </>
      ),
      art: <CalendarArt date={b.date} plays={b.plays} seconds={b.seconds} />,
      plainArt: true,
    });
  }

  // 10. 새로 만난 음악
  if (d.newCounts && !d.isFirstYear && (d.newCounts.artist > 0 || d.newCounts.track > 0)) {
    out.push({
      key: "new",
      tint: "#2f9a6b",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">새로 만난 음악</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              🌱 올해 처음 만난 아티스트는 <b><Num value={d.newCounts.artist} />명</b>이에요. 앨범 <b>{nf(d.newCounts.album)}개</b>, 곡 <b>{nf(d.newCounts.track)}곡</b>도 처음 들었어요.
            </div>
          </Rise>
        </>
      ),
      art: d.newArtistsByMonth ? <NewByMonth values={d.newArtistsByMonth} /> : undefined,
      plainArt: true,
    });
  }

  // 11. 올해의 장르
  if (d.tags.length > 0) {
    const tags = d.tags.slice(0, 8);
    const max = tags[0].score || 1;
    out.push({
      key: "tags",
      tint: "#8a5cd1",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">올해의 장르</div></Rise>
          <Rise i={1}><div className="aym-story-text">올 한 해를 채워준 장르</div></Rise>
          <Rise i={2}><div className="aym-story-name" style={{ fontSize: "7cqw" }}>{tags.slice(0, 3).map((t) => t.tag).join(" · ")}</div></Rise>
          <Rise i={3}>
            <div style={{ marginTop: "7cqw" }}>
              {tags.map((t, i) => (
                <div key={t.tag} style={{ display: "flex", alignItems: "center", gap: "3cqw", margin: "3.6cqw 0", fontSize: "4.2cqw", fontWeight: 600 }}>
                  <b className="num" style={{ width: "4cqw", color: "rgba(255,255,255,0.7)" }}>{i + 1}</b>
                  <span style={{ width: "28cqw", flexShrink: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.tag}</span>
                  <div style={{ flex: 1, height: "2.6cqw", borderRadius: "1.3cqw", background: "rgba(255,255,255,0.22)" }}>
                    <div className="aym-bar" style={{ width: `${(t.score / max) * 100}%`, height: "100%", borderRadius: "1.3cqw", background: "#fff", animationDelay: `${400 + i * 120}ms` }} />
                  </div>
                </div>
              ))}
            </div>
          </Rise>
        </>
      ),
    });
  }

  // 12. 달성 기록: 올해 넘은 이정표 (분 단위 청취 시간 포함)
  const achieved = d.achievements.reduce((a, b) => a + b.count, 0);
  if (achieved > 0) {
    const order = ["청취 시간", "곡", "아티스트", "스크로블", "앨범"];
    const sorted = [...d.achievements].sort((a, b) => order.indexOf(a.label) - order.indexOf(b.label));
    out.push({
      key: "achievements",
      tint: "#2f6fe0",
      node: (
        <>
          <Rise i={0}><div className="aym-story-label">달성 기록</div></Rise>
          <Rise i={1}>
            <div className="aym-story-text">
              올해 🏆 <b><Num value={achieved} />개</b>의 이정표를 넘었어요.
            </div>
          </Rise>
        </>
      ),
      art: <MilestoneList items={sorted.slice(0, 5)} />,
      plainArt: true,
    });
  }

  // 13. 마지막: 한눈에 요약 (+ 공유·전체 저장)
  const rows: { label: string; name: string; sub: string | null; thumb: ReactNode; to: DetailTarget }[] = [];
  if (d.top.artist[0]) rows.push({ label: "가장 많이 들은 아티스트", name: d.top.artist[0].name, sub: null, thumb: <Thumb kind="artist" artist={d.top.artist[0].name} em={1} />, to: itemTo("artist", d.top.artist[0]) });
  if (d.top.album[0]) rows.push({ label: "가장 많이 들은 앨범", name: d.top.album[0].name, sub: d.top.album[0].artist, thumb: <Thumb kind="album" artist={d.top.album[0].artist} album={d.top.album[0].name} em={1} />, to: itemTo("album", d.top.album[0]) });
  if (d.top.track[0]) rows.push({ label: "가장 많이 들은 노래", name: d.top.track[0].name, sub: d.top.track[0].artist, thumb: <Thumb kind="album" artist={d.top.track[0].artist} album={d.top.track[0].album} em={1} />, to: itemTo("track", d.top.track[0]) });
  out.push({
    key: "summary",
    tint: tints.album ?? "#c2602f",
    node: (
      <>
        <Rise i={0}><div className="aym-story-label">나의 {year} 리플레이</div></Rise>
        <Rise i={1}>
          <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: "4.4cqw" }}>
            {rows.map((r) => (
              <L as="li" plain to={r.to} key={r.label} style={{ display: "flex", gap: "3.4cqw", alignItems: "center" }}>
                <span style={{ fontSize: "12cqw", display: "flex", flexShrink: 0 }}>{r.thumb}</span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: "3.2cqw", fontWeight: 600, color: "rgba(255,255,255,0.8)" }}>{r.label}</div>
                  <div style={{ fontSize: "5.2cqw", fontWeight: 900, lineHeight: 1.2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</div>
                  {r.sub && <div style={{ fontSize: "3.3cqw", color: "rgba(255,255,255,0.8)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.sub}</div>}
                </div>
              </L>
            ))}
          </ul>
        </Rise>
        {d.time && d.stats && (
          <Rise i={2}>
            <div className="aym-story-text" style={{ fontSize: "5cqw", marginTop: "6cqw" }}>
              ⏱ <b>{nf(mins(d.time.total_seconds))}분</b> · 스크로블 <b>{nf(d.stats.total_scrobbles)}번</b>
            </div>
          </Rise>
        )}
        <Actions>
          <ShareButton spec={{ kind: "period", card: "summary", period: "year", anchor: String(year) }} label="🖼 공유 이미지 만들기" />
          <PickButton />
        </Actions>
      </>
    ),
  });

  assignMusic(out, d);
  return out;
}

// 슬라이드마다 "자기 곡 후보"를 정한다 (규칙): 슬라이드에 아티스트·앨범·곡 정보가 있으면 그 항목과 관련된 곡들(많이 들은 순).
// 정보가 없는 슬라이드(달성 기록 등)는 비워 두고, 실제로 틀 곡은 useSlideMusic 이 정한다.
function assignMusic(slides: Slide[], d: Data) {
  const pool = d.musicPool.filter((t) => t.artist);
  const asMusic = (t?: Top | null): Music | undefined => (t && t.artist ? { artist: t.artist, track: t.name, album: t.album } : undefined);
  const dedupe = (list: (Music | undefined)[]) => {
    const seen = new Set<string>();
    return list.filter((m): m is Music => !!m && !seen.has(musicKey(m)) && !!seen.add(musicKey(m)));
  };
  const byArtist = (...names: (string | null | undefined)[]) => names.flatMap((n) => pool.filter((t) => n && t.artist === n).map(asMusic));
  const byAlbum = (...albums: Top[]) => albums.flatMap((al) => pool.filter((t) => t.album && t.album === al.name && t.artist === al.artist).map(asMusic));
  const topArtist = d.top.artist[0]?.name;
  const topAlbum = d.top.album[0];
  const albumTop = d.details.album?.topTrack;
  const albumFirst: Music | undefined = albumTop && topAlbum?.artist ? { artist: topAlbum.artist, track: albumTop.name, album: topAlbum.name } : undefined;
  const leaderNames = [...d.leaders.reduce((m, l) => m.set(l.name, (m.get(l.name) ?? 0) + 1), new Map<string, number>()).entries()].sort((a, b) => b[1] - a[1]).map(([n]) => n);
  for (const s of slides) {
    let list: (Music | undefined)[] = [];
    if (s.key.startsWith("track")) list = s.key === "track" ? d.top.track.map(asMusic) : d.lists.track.map(asMusic);
    else if (s.key.startsWith("album")) list = s.key === "album" ? [albumFirst, ...byAlbum(...(topAlbum ? [topAlbum] : []))] : [...byAlbum(...d.lists.album)];
    else if (s.key.startsWith("artist")) list = s.key === "artist" ? byArtist(topArtist) : byArtist(...d.lists.artist.map((a) => a.name));
    else if (s.key === "time") list = byArtist(topArtist);
    else if (s.key === "alltime") list = byArtist(d.allTime?.name);
    else if (s.key === "leaders") list = byArtist(...leaderNames);
    else if (s.key === "summary") list = [...byArtist(topArtist), albumFirst, ...d.top.track.map(asMusic)];
    const m = dedupe(list);
    if (m.length) s.musics = m;
  }
}

// 곡을 정한다 (뒤로 돌아가도 같은 곡이 나오게 한 번에 정해 둔다).
// 1단계: 아티스트·앨범·곡 정보가 있는 슬라이드부터. 하나의 곡·앨범·아티스트가 주인공인 슬라이드를 먼저(곡 → 앨범 → 아티스트), 나머지를 슬라이드 순서대로 배정한다.
//        관련 곡 중 Deezer 에 있고 아직 안 나온 첫 곡. 주인공 슬라이드는 그런 곡이 없으면 이미 나온 곡이라도 다시 쓴다 (슬라이드 내용과 곡이 어긋나는 것보다 낫다).
// 2단계: 남은 슬라이드는 올해 많이 들은 곡 후보에서 다음으로 안 쓴 곡. 한 번 나온 곡은 다시 쓰지 않고, 쓸 곡이 없으면 null(지금 곡이 이어진다).
const HERO_RANK: Record<string, number> = { track: 0, album: 1, artist: 2 };
const MAX_TRIES = 6;                               // 슬라이드 하나에서 Deezer 에 물어보는 후보 곡 수 (처음 여는 해는 못 찾는 곡마다 시간이 걸려서 상한을 둔다)
function useSlideMusic(slides: Slide[], candidates: Music[]): Record<string, Music | null> {
  const [assigned, setAssigned] = useState<Record<string, Music | null>>({});
  const plan = slides.map((x) => `${x.key}\t${(x.musics ?? []).map(musicKey).join("|")}`).join("\n");        // 슬라이드 모양(배경색 등)이 바뀌어도 곡 배정은 다시 하지 않는다
  useEffect(() => {
    setAssigned({});
    if (slides.length === 0) return;
    let cancelled = false;
    (async () => {
      const used = new Set<string>();
      const out: Record<string, Music | null> = {};
      const playable = async (m: Music) => !!(await previewUrl(m));
      const fresh = async (m: Music) => !used.has(musicKey(m)) && playable(m);
      const take = (s: Slide, m: Music | null) => {
        if (m) {
          used.add(musicKey(m));
          warmMusic(m);                            // 곡 파일을 미리 받아 둔다
        }
        out[s.key] = m;
        setAssigned({ ...out });
      };
      const rank = (x: Slide) => HERO_RANK[x.key] ?? 3;
      const order = slides.map((x, i) => ({ x, i })).sort((a, b) => rank(a.x) - rank(b.x) || a.i - b.i).map((e) => e.x);
      const rest: Slide[] = [];
      for (const s of order) {                     // 1단계
        let chosen: Music | null = null;
        for (const m of (s.musics ?? []).slice(0, MAX_TRIES)) {
          if (await fresh(m)) {
            chosen = m;
            break;
          }
          if (cancelled) return;
        }
        if (!chosen && rank(s) < 3) {              // 주인공 슬라이드: 이미 나온 곡이라도 그 슬라이드의 곡을 쓴다
          for (const m of (s.musics ?? []).slice(0, MAX_TRIES)) {
            if (await playable(m)) {
              chosen = m;
              break;
            }
          }
        }
        if (cancelled) return;
        if (chosen) take(s, chosen);
        else rest.push(s);
      }
      let next = 0;
      for (const s of slides.filter((x) => rest.includes(x))) {        // 2단계 (슬라이드 순서대로)
        let chosen: Music | null = null;
        while (next < candidates.length) {
          const c = candidates[next++];
          if (await fresh(c)) {
            chosen = c;
            break;
          }
          if (cancelled) return;
        }
        if (cancelled) return;
        take(s, chosen);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan, candidates]);
  return assigned;
}

// ── 모든 슬라이드를 이미지로 한 번에 저장 ───────────────────────────
// 화면 밖에 1080x1920(360x640 의 3배) 카드를 하나 두고 슬라이드를 차례로 그려 PNG 로 만든 뒤 ZIP 한 파일로 내려받는다.
// 숫자는 굴러가지 않고 최종 값으로 그려진다(StaticMotion). 서버가 준 커버가 다 뜰 때까지 기다린 뒤 찍는다.


// 표지가 모두 data: 주소로 들어와 그려질 때까지 기다린다. 시간 안에 다 안 차거나 받기에 실패한 표지가 있으면 false.
const coversReady = (el: HTMLElement) => {
  if (el.querySelector("[data-pending]")) return false;
  return [...el.querySelectorAll("img")].every((i) => i.complete && i.naturalWidth > 0 && (i.src.startsWith("data:") || !i.src.includes("/api/")));
};

async function settle(el: HTMLElement): Promise<boolean> {
  await document.fonts?.ready;
  const t0 = Date.now();
  let ok = coversReady(el);
  while (!ok && Date.now() - t0 < 30000) {
    await new Promise((r) => setTimeout(r, 80));
    ok = coversReady(el);
  }
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  return ok;
}

const dataUrlToBytes = (url: string) => {
  const bin = atob(url.slice(url.indexOf(",") + 1));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
};

type PickItem = { slide: Slide; no: number };       // no = 전체 슬라이드 안에서의 번호(1부터). 파일 이름에 그대로 쓴다

async function exportSlides(year: number, items: PickItem[], onProgress: (done: number, total: number) => void): Promise<{ files: { name: string; data: Uint8Array }[]; missing: number[] }> {
  const host = document.createElement("div");
  host.style.cssText = "position:fixed;left:-10000px;top:0;width:360px;height:640px;pointer-events:none;";
  const card = document.createElement("div");
  card.className = "aym-story aym-export";
  card.style.cssText = "width:360px;height:640px;border-radius:0;box-shadow:none;";
  host.appendChild(card);
  document.body.appendChild(host);
  const root = createRoot(card);
  const files: { name: string; data: Uint8Array }[] = [];
  const missing: number[] = [];       // 표지를 끝내 못 불러온 장 (번호)
  let fontCSS: string | undefined;     // 글꼴 임베딩은 느려서 한 번만 계산해 모든 장에 재사용한다
  try {
    for (let i = 0; i < items.length; i++) {
      const { slide, no } = items[i];
      // 표지가 다 찰 때까지 최대 3번 시도한다 (다시 그릴 때마다 키를 바꿔 표지를 처음부터 다시 받는다)
      let ok = false;
      for (let attempt = 0; attempt < 3 && !ok; attempt++) {
        flushSync(() => root.render(<StaticMotion.Provider value={true}><SlideView key={`${no}-${attempt}`} slide={slide} year={year} /></StaticMotion.Provider>));
        ok = await settle(card);
      }
      if (!ok) missing.push(no);
      if (fontCSS === undefined) fontCSS = await getFontEmbedCSS(card);
      const url = await toPng(card, { pixelRatio: 3, width: 360, height: 640, cacheBust: false, includeQueryParams: true, fontEmbedCSS: fontCSS });
      files.push({ name: `replay-${year}-${String(no).padStart(2, "0")}-${slide.key}.png`, data: dataUrlToBytes(url) });
      onProgress(i + 1, items.length);
    }
  } finally {
    root.unmount();
    host.remove();
  }
  return { files, missing };
}

function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

const SLIDE_LABEL: Record<string, string> = {
  time: "나의 올해", artist: "아티스트 1위", "artist-top10": "아티스트 TOP 10", album: "앨범 1위", "album-top10": "앨범 TOP 10", track: "노래 1위", "track-top10": "노래 TOP 10",
  alltime: "올해와 역대", leaders: "월별 1위", month: "가장 몰입한 달", hour: "청취 시간대", day: "가장 많이 들은 날", new: "새로 만난 음악", tags: "올해의 장르", achievements: "달성 기록", summary: "요약",
};
const PICK_EVENT = "aym-story-pick";

// 마지막 장의 버튼: 이미지 고르기 패널을 연다 (패널은 뷰어가 그린다)
function PickButton() {
  return (
    <button onClick={() => window.dispatchEvent(new Event(PICK_EVENT))} title="저장할 슬라이드를 골라 1080×1920 이미지로 받아요">
      📥 이미지 저장…
    </button>
  );
}

// 저장할 슬라이드를 고르는 패널. 한 장이면 PNG 한 장, 여러 장이면 ZIP 한 파일로 내려받는다.
function PickPanel({ year, slides, onClose }: { year: number; slides: Slide[]; onClose: () => void }) {
  const [picked, setPicked] = useState<Set<number>>(() => new Set(slides.map((_, i) => i)));
  const [state, setState] = useState<{ done: number; total: number } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const all = picked.size === slides.length;
  const toggle = (i: number) =>
    setPicked((p) => {
      const n = new Set(p);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const run = async () => {
    const items: PickItem[] = [...picked].sort((a, b) => a - b).map((i) => ({ slide: slides[i], no: i + 1 }));
    if (!items.length) return;
    setMessage(null);
    setState({ done: 0, total: items.length });
    try {
      const { files, missing } = await exportSlides(year, items, (done, total) => setState({ done, total }));
      if (files.length === 1) saveBlob(new Blob([files[0].data as BlobPart], { type: "image/png" }), files[0].name);
      else saveBlob(new Blob([makeZip(files) as BlobPart], { type: "application/zip" }), `replay-${year}.zip`);
      setMessage(missing.length ? `표지를 못 불러온 장이 있어요(${missing.join(", ")}번). 그 장만 다시 골라 저장해 보세요.` : `${files.length}장을 저장했어요.`);
    } catch (e) {
      setMessage((e as Error).message || "이미지를 만들지 못했어요");
    } finally {
      setState(null);
    }
  };
  return (
    <div className="aym-story-pick" role="dialog" aria-label="저장할 이미지 고르기" onClick={(e) => e.stopPropagation()}>
      <div className="head">
        <b>저장할 이미지 고르기</b>
        <button onClick={onClose} aria-label="닫기" disabled={state !== null}>✕</button>
      </div>
      <div className="bar">
        <button onClick={() => setPicked(all ? new Set() : new Set(slides.map((_, i) => i)))} disabled={state !== null}>
          {all ? "전체 해제" : "전체 선택"}
        </button>
        <span>{picked.size} / {slides.length}장</span>
      </div>
      <ul>
        {slides.map((sl, i) => (
          <li key={sl.key}>
            <label>
              <input type="checkbox" checked={picked.has(i)} onChange={() => toggle(i)} disabled={state !== null} />
              <span className="n">{i + 1}</span>
              <span className="l">{SLIDE_LABEL[sl.key] ?? sl.key}</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="foot">
        {message && <div className="msg">{message}</div>}
        <button className="go" onClick={run} disabled={state !== null || picked.size === 0}>
          {state ? `저장 중… ${state.done}/${state.total}` : picked.size === 1 ? "1장 저장 (PNG)" : `${picked.size}장 저장 (ZIP)`}
        </button>
      </div>
    </div>
  );
}

// ── 뷰어 ────────────────────────────────────────────────────────────

export function ReplayStory({ year, onClose }: { year: number; onClose: () => void }) {
  useTimeZone();
  const [data, setData] = useState<Data | null>(null);
  const [tints, setTints] = useState<Record<string, string>>({});
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [picking, setPicking] = useState(false);
  const [musicOn, setMusicOn] = useState(readMusicOn);
  const [detailOpen, setDetailOpen] = useState(false);   // 이름을 눌러 연 상세 서랍이 Replay 위에 떠 있는 동안: 슬라이드·음악을 멈추고 키 입력은 서랍이 받는다
  const pressedAt = useRef(0);
  const openDetail = useDetail();
  const openFromStory = useCallback((t: DetailTarget) => {
    setDetailOpen(true);
    openDetail(t);
  }, [openDetail]);
  useEffect(() => {
    const sync = () => setDetailOpen(hashToTarget(window.location.hash) !== null);     // 서랍을 닫거나 뒤로 가기로 빠져나오면 주소 해시가 지워진다
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  const partial = year === currentYear();

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setIndex(0);
    loadYear(year).then((d) => !cancelled && setData(d));
    return () => {
      cancelled = true;
    };
  }, [year]);

  // TOP 슬라이드 배경색: 1위 커버의 대표색 (흰 글씨가 읽히게 밝기를 눌러 준다)
  useEffect(() => {
    if (!data) return;
    let cancelled = false;
    (["artist", "album", "track"] as const).forEach((k) => {
      const first = data.top[k][0];
      if (!first) return;
      const p = k === "artist" ? cover("artist", first.name) : cover("album", first.artist, k === "album" ? first.name : first.album);
      p.then((img) => {
        const c = img ? dominantColor(img) : null;
        if (!cancelled && c) setTints((t) => ({ ...t, [k]: calm(c, TINT_FALLBACK[k]) }));
      });
    });
    return () => {
      cancelled = true;
    };
  }, [data]);

  const slides = useMemo(() => (data ? buildSlides(year, data, tints, partial) : []), [data, tints, year, partial]);
  const last = slides.length - 1;
  const next = useCallback(() => setIndex((i) => Math.min(i + 1, Math.max(last, 0))), [last]);
  const prev = useCallback(() => setIndex((i) => Math.max(i - 1, 0)), []);

  useEffect(() => {
    const open = () => setPicking(true);
    window.addEventListener(PICK_EVENT, open);
    return () => window.removeEventListener(PICK_EVENT, open);
  }, []);

  // 키보드
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (detailOpen) return;                              // 서랍이 열려 있으면 Esc·방향키는 서랍 몫이다
      if (picking) {
        if (e.key === "Escape") setPicking(false);
        return;
      }
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight" || e.key === " ") {
        e.preventDefault();
        next();
      } else if (e.key === "ArrowLeft") prev();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [next, prev, onClose, picking, detailOpen]);

  // 배경 스크롤 잠금 (키 처리와 따로 둔다: 상세 서랍도 같은 값을 잠갔다 풀어서, 서랍을 여닫을 때 이 값이 흔들리면 안 된다)
  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, []);

  const slide = slides[index];
  const candidates = useMemo<Music[]>(() => (data?.musicPool ?? []).filter((t) => t.artist).map((t) => ({ artist: t.artist!, track: t.name, album: t.album })), [data]);
  const assigned = useSlideMusic(slides, candidates);
  const { now: playing, blocked: musicBlocked } = useReplayMusic(slide ? assigned[slide.key] ?? undefined : undefined, musicOn, paused || picking || detailOpen);
  const tapZone = (dir: "prev" | "next") => (e: React.MouseEvent) => {
    e.stopPropagation();
    if (Date.now() - pressedAt.current > 300) return;     // 길게 누른 것(멈춤)은 이동으로 치지 않는다
    if (dir === "next") next();
    else prev();
  };

  return (
    <div className="aym-story-back" role="dialog" aria-modal="true" aria-label={`${year} 리플레이`} onClick={onClose}>
      <button className="aym-story-nav left" onClick={(e) => { e.stopPropagation(); prev(); }} aria-label="이전" disabled={index === 0}>‹</button>
      <div
        className="aym-story"
        onClick={(e) => e.stopPropagation()}
        onPointerDown={() => {
          pressedAt.current = Date.now();
          setPaused(true);
        }}
        onPointerUp={() => setPaused(false)}
        onPointerLeave={() => setPaused(false)}
        onPointerCancel={() => setPaused(false)}
        style={{ ["--dur" as string]: `${SLIDE_MS}ms` }}
      >
        {/* 진행 막대 */}
        <div className="aym-story-bars" aria-hidden>
          {slides.map((s, i) => (
            <i key={s.key} className={i < index ? "done" : i === index ? "on" : undefined}>
              <b
                key={i === index ? `on${index}` : "x"}
                style={i === index && (paused || picking || detailOpen) ? { animationPlayState: "paused" } : undefined}
                onAnimationEnd={i === index && i < last ? next : undefined}
              />
            </i>
          ))}
        </div>
        <button className="aym-story-close" onClick={onClose} aria-label="닫기">✕</button>
        <button
          className="aym-story-sound"
          onClick={(e) => {
            e.stopPropagation();
            setMusicOn((v) => {
              saveMusicOn(!v);
              return !v;
            });
          }}
          onPointerDown={(e) => e.stopPropagation()}
          aria-label={musicOn ? "배경 음악 끄기" : "배경 음악 켜기"}
          aria-pressed={musicOn}
        >
          ♪
        </button>
        {musicOn && musicBlocked && <div className="aym-story-nowplaying">♪ 화면을 한 번 누르면 음악이 나와요</div>}
        {musicOn && !musicBlocked && playing && <div className="aym-story-nowplaying">♪ {playing.track} · {playing.artist}</div>}

        {!data ? (
          <SlideView key="loading" year={year} slide={{ key: "loading", tint: "#4b4b56", node: <div className="aym-story-text" style={{ opacity: 0.8 }}>한 해의 기록을 모으는 중…</div> }} />
        ) : slides.length === 0 ? (
          <SlideView key="empty" year={year} slide={{ key: "empty", tint: "#4b4b56", node: <div className="aym-story-text">{year}년에는 기록이 없어요.</div> }} />
        ) : (
          <StoryOpen.Provider value={openFromStory}>
            <SlideView key={slide.key} slide={slide} year={year} />
          </StoryOpen.Provider>
        )}

        {/* 탭 영역: 왼쪽 1/3 은 이전, 오른쪽 2/3 는 다음 (공유 버튼 등은 이 위에 떠서 눌린다) */}
        {picking && <PickPanel year={year} slides={slides} onClose={() => setPicking(false)} />}
        <div className="aym-story-tap left" onClick={tapZone("prev")} />
        <div className="aym-story-tap right" onClick={tapZone("next")} />
      </div>
      <button className="aym-story-nav right" onClick={(e) => { e.stopPropagation(); next(); }} aria-label="다음" disabled={!data || index >= last}>›</button>
    </div>
  );
}

// ── 시작 버튼: [연도 ▾] [🎬 리플레이] ───────────────────────────────

export function ReplayButton() {
  const [years, setYears] = useState<number[]>([]);
  const [year, setYear] = useState<number | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getJson<{ years: number[] }>(`/api/listening/yearly`).then((d) => {
      if (cancelled || !d?.years?.length) return;
      setYears(d.years);
      setYear(d.years[d.years.length - 1]);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!years.length || year === null) return null;
  return (
    <>
      <div className="aym-seg" role="group" aria-label="리플레이">
        {years.length > 1 && (
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            aria-label="리플레이 연도"
            style={{ background: "transparent", border: 0, padding: "0.3rem 0.4rem 0.3rem 0.8rem", fontWeight: 700, fontSize: "0.88rem", borderRadius: 999 }}
          >
            {[...years].reverse().map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </select>
        )}
        <button onClick={() => setOpen(true)} style={{ background: "var(--key)", color: "#fff" }}>🎬 리플레이</button>
      </div>
      {/* 문서 맨 바깥에 그린다: 제목줄 안에 두면 제목줄의 글자 스타일(회색·다른 글꼴)이 스토리 안으로 상속된다 */}
      {open && createPortal(<ReplayStory year={year} onClose={() => setOpen(false)} />, document.body)}
    </>
  );
}

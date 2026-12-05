import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { BASE_URL } from "./config";
import { RankRow } from "./RankRow";
import { fmtHM } from "./format";
import { ConsistencyLine, Sparkline, type ConsistencyResult, type TopItem } from "./Consistency";
import { DiscoveryList } from "./DiscoveryList";
import { Num, Skeleton } from "./motion";
import { ShareButton } from "./Share";
import { FavoritesView } from "./Favorites";
import { CAT } from "./theme";
import { MissingCovers } from "./CoverFix";
import { AlbumRegistry } from "./AlbumRegistry";
import { MissingArtists } from "./ArtistFix";
import { MergeArtists } from "./ArtistMerge";
import { MergeTitles } from "./TitleMerge";
import { LinkButton, PAGE, PREVIEW, bigNumber, itemTarget, label, type Category, type Item } from "./DetailViews";
import { useDetail, type DetailTarget } from "./detail";

// Last.fm 라이브러리처럼: 순위 목록(막대). 항목을 누르면 아티스트 / 앨범 / 곡 상세가 오른쪽 서랍(DetailDrawer)으로 열린다.

type ListResult = { category: Category; total: number; total_plays: number; offset: number; items: Item[] };


export type SortMode = "plays" | "time" | "even" | "biased" | "first";

const SORTS: { id: SortMode; label: string; hint?: string }[] = [
  { id: "plays", label: "많이 들은 순" },
  { id: "time", label: "오래 들은 순", hint: "청취 시간 = 스크로블 횟수 × 곡 길이 (끝까지 들었다고 가정한 추정치). 긴 곡·긴 앨범이 위로 올라옵니다." },
  { id: "even", label: "꾸준히 들은 순", hint: "처음 들은 달부터 지금까지 월별 재생이 가장 고르게 퍼진 순입니다. 지금은 안 듣는 항목은 마지막 달들이 비어 점수가 내려갑니다." },
  { id: "biased", label: "몰아 들은 순", hint: "한 시기에 몰아서 들은 항목이 위로 옵니다 (월별 재생이 가장 한쪽에 치우친 순)." },
  { id: "first", label: "처음 들은 순", hint: "처음 들은 날짜가 최근인 순 (새로 발견한 항목)." },
];

type View =
  | { type: "top" }
  | { type: "list"; category: Category }
  | { type: "covers" }
  | { type: "favorites" }
  | { type: "artists" }
  | { type: "registry" }
  | { type: "merge"; target?: "artist" | "album" | "track"; artist?: string };






// 다른 파일들이 쓰는 이름. 상세 대상은 detail.tsx 의 DetailTarget 과 같다
export type LibraryTarget = DetailTarget;
// list: 정렬을 정해 목록으로 이동 (상세는 openDetail 로 서랍에서 열리므로 여기 없다)
export type LibraryRequest = { id: number; list?: { category: Category; sort: SortMode } };

// 병합·누락 관리처럼 자주 안 쓰는 정리 기능은 한 메뉴로 모은다
function ToolsMenu({ current, onPick }: { current: View["type"]; onPick: (v: View) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const tools: { icon: string; title: string; desc: string; view: View }[] = [
    { icon: "🔗", title: "병합", desc: "이름이 다르게 적힌 같은 아티스트·앨범·곡을 하나로 합쳐요", view: { type: "merge", target: "artist" } },
    { icon: "👤", title: "아티스트 누락", desc: "아티스트가 비어 있는 기록을 직접 채워요", view: { type: "artists" } },
    { icon: "🏷", title: "앨범 이름 맞추기", desc: "MusicBrainz 에 등록된 이름과 다른 앨범을 찾아 이름을 바꿔요", view: { type: "registry" } },
    { icon: "🖼", title: "커버 누락", desc: "자동으로 못 찾은 커버를 직접 지정해요", view: { type: "covers" } },
  ];
  const active = tools.some((t) => t.view.type === current);
  return (
    <div ref={box} style={{ position: "relative", marginLeft: "auto" }}>
      <button onClick={() => setOpen((v) => !v)} aria-haspopup="menu" aria-expanded={open} style={active ? { background: "var(--text)", color: "#111" } : undefined}>
        정리 도구 <span aria-hidden style={{ opacity: 0.7 }}>▾</span>
      </button>
      {open && (
        <div role="menu" style={{ position: "absolute", right: 0, top: "calc(100% + 8px)", zIndex: 60, width: 320, maxWidth: "calc(100vw - 28px)", padding: "0.4rem", borderRadius: 20, background: "#18181b", border: "1px solid var(--line)", boxShadow: "0 20px 60px rgba(0,0,0,0.6)" }}>
          {tools.map((t) => (
            <button
              key={t.title}
              role="menuitem"
              onClick={() => {
                onPick(t.view);
                setOpen(false);
              }}
              style={{ display: "flex", gap: "0.8rem", alignItems: "flex-start", width: "100%", textAlign: "left", background: t.view.type === current ? "var(--surface-2)" : "transparent", borderRadius: 14, padding: "0.65rem 0.8rem", fontWeight: 500 }}
            >
              <span aria-hidden style={{ fontSize: "1.2rem", lineHeight: 1.3 }}>{t.icon}</span>
              <span>
                <span style={{ display: "block", fontWeight: 700 }}>{t.title}</span>
                <span style={{ display: "block", fontSize: "0.8rem", color: "var(--text-3)", lineHeight: 1.4 }}>{t.desc}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Library({ query, request }: { query: (extra?: Record<string, string | number>) => string; request?: LibraryRequest | null }) {
  const openDetail = useDetail();
  const [view, setView] = useState<View>({ type: "top" });
  const [sort, setSort] = useState<SortMode>("plays");          // 목록·Top 10 정렬 기준
  const [minPlays, setMinPlays] = useState(20);                   // 꾸준함/몰림 순위의 후보 기준
  const [minMonths, setMinMonths] = useState(12);

  // 요청이 오면 그 종류의 목록으로 간다 (상세는 서랍에서 열리므로 여기서 다루지 않는다)
  useEffect(() => {
    if (!request?.list) return;
    setSort(request.list.sort);
    setView({ type: "list", category: request.list.category });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request?.id]);

  const openItem = (kind: Category, it: Item) => openDetail(itemTarget(kind, it));

  const CAT_LABEL: Record<Category, string> = { artist: "아티스트", album: "앨범", track: "트랙" };
  const showSortBar = view.type === "top" || view.type === "list";
  const sortInfo = SORTS.find((x) => x.id === sort);

  return (
    <div id="library" style={{ textAlign: "left" }}>
      <div className="aym-h3">
        <h3>라이브러리</h3>
        <span>아티스트·앨범·곡 순위와 상세</span>
      </div>

      {/* 보기 전환: 하나의 알약 묶음 + 오른쪽에 정리 도구 메뉴 */}
      <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap", marginBottom: "0.9rem" }}>
        <div className="aym-seg scroll" role="group" aria-label="보기">
          <button aria-pressed={view.type === "top"} onClick={() => setView({ type: "top" })}>Top 10</button>
          {(["artist", "album", "track"] as Category[]).map((c) => (
            <button key={c} aria-pressed={view.type === "list" && view.category === c} onClick={() => setView({ type: "list", category: c })}>
              <i aria-hidden style={{ display: "inline-block", width: 7, height: 7, borderRadius: "50%", background: CAT[c].main, marginRight: 7 }} />
              {CAT_LABEL[c]}
            </button>
          ))}
          <button aria-pressed={view.type === "favorites"} onClick={() => setView({ type: "favorites" })} title="좋아요(♥)한 곡 모아 보기">♥ 좋아요</button>
        </div>
        <ToolsMenu current={view.type} onPick={(v) => setView(v)} />
      </div>

      {showSortBar && (
        <div style={{ marginBottom: "0.9rem" }}>
          <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", flexWrap: "wrap" }}>
            <div className="aym-seg sm scroll" role="group" aria-label="정렬">
              {SORTS.map((o) => (
                <button key={o.id} aria-pressed={sort === o.id} onClick={() => setSort(o.id)}>{o.label}</button>
              ))}
            </div>
            {view.type === "list" && (sort === "plays" || sort === "time") && (
              <span style={{ marginLeft: "auto" }}>
                <ShareButton spec={{ kind: "period", card: "top", period: "all", cat: view.category, metric: sort }} label="🖼 Top 이미지" />
              </span>
            )}
          </div>
          {sortInfo?.hint && <p style={{ color: "var(--text-3)", fontSize: "0.8rem", margin: "0.6rem 0 0" }}>{sortInfo.hint}</p>}
          {(sort === "even" || sort === "biased") && (
            <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", alignItems: "center", margin: "0.6rem 0 0", color: "var(--text-3)", fontSize: "0.85rem" }}>
              <label>
                최소 재생{" "}
                <input type="number" min={5} value={minPlays} style={{ width: 64 }} onChange={(e) => setMinPlays(Math.max(5, Number(e.target.value) || 5))} />
                회
              </label>
              <label>
                최소 기간{" "}
                <input type="number" min={2} value={minMonths} style={{ width: 56 }} onChange={(e) => setMinMonths(Math.max(2, Number(e.target.value) || 2))} />
                개월
              </label>
            </div>
          )}
        </div>
      )}

      {view.type === "top" && (
        <TopView
          key={`${sort}|${minPlays}|${minMonths}`}
          sort={sort}
          minPlays={minPlays}
          minMonths={minMonths}
          query={query}
          onOpen={openItem}
          onTarget={openDetail}
          onAll={(c) => setView({ type: "list", category: c })}
        />
      )}
      {view.type === "list" && (
        <ListView
          key={`${view.category}|${sort}|${minPlays}|${minMonths}`}
          category={view.category}
          sort={sort}
          minPlays={minPlays}
          minMonths={minMonths}
          query={query}
          onOpen={(it) => openItem(view.category, it)}
          onTarget={openDetail}
        />
      )}
      {view.type === "covers" && <MissingCovers />}
      {view.type === "favorites" && <FavoritesView onOpen={(f) => openDetail({ kind: "track", name: f.name, artist: f.artist, album: null })} />}
      {view.type === "artists" && <MissingArtists />}
      {view.type === "registry" && <AlbumRegistry />}
      {view.type === "merge" && (
        <>
          <div className="aym-seg" role="group" aria-label="병합 대상" style={{ marginBottom: "1rem" }}>
            {(["artist", "album", "track"] as const).map((k) => (
              <button key={k} aria-pressed={(view.target ?? "artist") === k} onClick={() => setView({ type: "merge", target: k, artist: view.artist })}>
                <i aria-hidden style={{ display: "inline-block", width: 7, height: 7, borderRadius: "50%", background: CAT[k].main, marginRight: 7 }} />
                {k === "artist" ? "아티스트" : k === "album" ? "앨범" : "곡"}
              </button>
            ))}
          </div>
          {(view.target ?? "artist") === "artist" ? (
            <MergeArtists onPair={(a) => setView({ type: "merge", target: "album", artist: a })} />
          ) : (
            <MergeTitles
              key={`${view.target}|${view.artist ?? ""}`}
              kind={view.target as "album" | "track"}
              initialArtist={view.artist ?? ""}
              onOtherKind={(k, a) => setView({ type: "merge", target: k, artist: a })}
            />
          )}
        </>
      )}
    </div>
  );
}


type RankedRow = { key: string; item: Item; barFraction?: number; barText?: string; extra?: ReactNode };

// 정렬 기준에 따라 알맞은 API 에서 순위 줄을 가져온다. paged: 전체 목록(50개씩 더 보기) / 아니면 Top 10 요약(꾸준함 그래프 포함)
function useRanked(category: Category, sort: SortMode, minPlays: number, minMonths: number, query: (e?: Record<string, string | number>) => string, paged: boolean) {
  const [rows, setRows] = useState<RankedRow[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const size = paged ? PAGE : PREVIEW;

  const load = useCallback(
    (offset: number) => {
      setLoading(true);
      setError(null);
      const done = () => setLoading(false);
      const fail = (e: Error) => setError(e.message);
      const merge = (next: RankedRow[]) => setRows((prev) => (offset === 0 ? next : [...prev, ...next]));

      if (sort === "even" || sort === "biased") {
        fetch(`${BASE_URL}/api/music/consistency${query({ category, sort, min_plays: minPlays, min_months: minMonths, limit: offset + size })}`)
          .then((r) => r.json())
          .then((d: ConsistencyResult & { error?: string }) => {
            if (d.error) return setError(d.error);
            setTotal(d.total_candidates);
            setNote(d.months.length ? `${d.months[0]} ~ ${d.months[d.months.length - 1]} 기준` : null);
            merge(
              d.results.slice(offset).map((r) => ({
                key: r.key,
                item: { name: r.name, artist: r.artist, album: r.album, count: r.plays },
                barFraction: r.evenness ?? 0,
                barText: r.evenness === null ? "-" : `${Math.round(r.evenness * 100)}%`,
                extra: (
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 2, marginTop: 3 }}>
                    <Sparkline monthly={r.monthly} months={d.months} width={Math.min(120, d.months.length * 4)} height={16} />
                    <span style={{ color: "#888", fontSize: "0.75rem" }}>
                      {r.plays.toLocaleString()}회 · {r.first_month} 시작 · {r.active_months}/{r.months}개월 청취 · 최다 {r.peak_month} ({Math.round(r.peak_share * 100)}%)
                      {r.months_since_last >= 1 ? ` · 마지막 청취 ${r.months_since_last}개월 전` : ""}
                    </span>
                  </div>
                ),
              }))
            );
          })
          .catch(fail)
          .finally(done);
      } else if (paged) {
        fetch(`${BASE_URL}/api/library/list${query({ category, offset, limit: size, metric: sort })}`)
          .then((r) => r.json())
          .then((d: ListResult & { error?: string }) => {
            if (d.error) return setError(d.error);
            setTotal(d.total);
            const byTime = sort === "time";
            const max = (byTime ? d.items[0]?.seconds : d.items[0]?.count) ?? 1;
            merge(
              d.items.map((it) => ({
                key: `${it.artist}|${it.name}`,
                item: it,
                barFraction: byTime ? (it.seconds ?? 0) / Math.max(1, max) : undefined,
                barText: byTime ? `${fmtHM(it.seconds ?? 0)} · ${it.count.toLocaleString()}회` : undefined,
              }))
            );
          })
          .catch(fail)
          .finally(done);
      } else {
        // Top 10 요약: 항목마다 월별 재생 그래프(꾸준함)를 함께 보여 준다
        fetch(`${BASE_URL}/api/music/top${query({ category, limit: size, metric: sort })}`)
          .then((r) => r.json())
          .then((d: { error?: string; months: string[]; results: TopItem[] }) => {
            if (d.error) return setError(d.error);
            const byTime = sort === "time";
            const max = (byTime ? d.results[0]?.seconds : d.results[0]?.count) ?? 1;
            setTotal(d.results.length);
            merge(
              d.results.map((it) => ({
                key: `${it.artist}|${it.name}`,
                item: it,
                barFraction: byTime ? (it.seconds ?? 0) / Math.max(1, max) : undefined,
                barText: byTime ? fmtHM(it.seconds ?? 0) : undefined,
                extra: <ConsistencyLine c={it.consistency} months={d.months} plays={byTime ? it.count : undefined} />,
              }))
            );
          })
          .catch(fail)
          .finally(done);
      }
    },
    [category, sort, minPlays, minMonths, query, paged, size]
  );

  useEffect(() => {
    setRows([]);
    setTotal(null);
    load(0);
  }, [load]);

  return { rows, total, loading, error, note, load };
}

function RankRows({ rows, category, onOpen }: { rows: RankedRow[]; category: Category; onOpen: (i: Item) => void }) {
  const max = rows[0]?.item.count ?? 1;
  return (
    <>
      {rows.map((r, i) => (
        <RankRow key={r.key} rank={i + 1} item={r.item} max={max} kind={category} onOpen={() => onOpen(r.item)} barFraction={r.barFraction} barText={r.barText} extra={r.extra} />
      ))}
    </>
  );
}

function ListView({
  category,
  sort,
  minPlays,
  minMonths,
  query,
  onOpen,
  onTarget,
}: {
  category: Category;
  sort: SortMode;
  minPlays: number;
  minMonths: number;
  query: (e?: Record<string, string | number>) => string;
  onOpen: (i: Item) => void;
  onTarget: (t: LibraryTarget) => void;
}) {
  const noun = category === "artist" ? "Artists" : category === "album" ? "Albums" : "Tracks";
  if (sort === "first") return <DiscoveryList cat={category} query={query} onOpen={onTarget} />;
  return <ListBody category={category} sort={sort} minPlays={minPlays} minMonths={minMonths} query={query} onOpen={onOpen} noun={noun} />;
}

function ListBody({ category, sort, minPlays, minMonths, query, onOpen, noun }: { category: Category; sort: SortMode; minPlays: number; minMonths: number; query: (e?: Record<string, string | number>) => string; onOpen: (i: Item) => void; noun: string }) {
  const { rows, total, loading, error, note, load } = useRanked(category, sort, minPlays, minMonths, query, true);
  const filtered = sort === "even" || sort === "biased";
  return (
    <>
      <div style={label}>{filtered ? `${noun} · 조건에 맞는 항목` : `${noun} scrobbled`}</div>
      <div style={{ ...bigNumber, marginBottom: filtered && note ? "0.2rem" : "1rem" }}>{total === null ? "…" : <Num value={total} />}</div>
      {filtered && note && <div style={{ color: "#999", fontSize: "0.8rem", marginBottom: "1rem" }}>{note}</div>}
      {error && <p style={{ color: "#d66" }}>{error}</p>}
      {total === null && !error && <Skeleton lines={5} height={44} />}
      <RankRows rows={rows} category={category} onOpen={onOpen} />
      {total !== null && rows.length === 0 && filtered && <p style={{ color: "#888" }}>조건에 맞는 항목이 없습니다. 최소 재생·기간을 낮춰 보세요.</p>}
      {total !== null && rows.length < total && (
        <div style={{ textAlign: "center", margin: "1rem 0" }}>
          <button disabled={loading} onClick={() => load(rows.length)} style={{ padding: "0.5rem 1.2rem" }}>
            {loading ? "불러오는 중..." : `더 보기 (${rows.length}/${total})`}
          </button>
        </div>
      )}
    </>
  );
}

// 기본 화면: 아티스트·곡·앨범 Top 10 (정렬 기준은 위 버튼). 각 구역의 "전체 보기"로 전체 목록으로 간다.
function TopView({
  sort,
  minPlays,
  minMonths,
  query,
  onOpen,
  onTarget,
  onAll,
}: {
  sort: SortMode;
  minPlays: number;
  minMonths: number;
  query: (e?: Record<string, string | number>) => string;
  onOpen: (k: Category, i: Item) => void;
  onTarget: (t: LibraryTarget) => void;
  onAll: (c: Category) => void;
}) {
  return (
    <>
      {([
        ["artist", "Artists"],
        ["track", "Tracks"],
        ["album", "Albums"],
      ] as [Category, string][]).map(([kind, title]) => (
        <section key={kind} style={{ marginTop: "1.5rem" }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "1rem", marginBottom: "0.4rem" }}>
            <h3 style={{ fontWeight: 400, margin: "0.6rem 0", borderLeft: `4px solid ${CAT[kind].main}`, paddingLeft: "0.6rem" }}>{title}</h3>
            <span style={{ display: "flex", alignItems: "center", gap: "0.8rem" }}>
              {(sort === "plays" || sort === "time") && <ShareButton spec={{ kind: "period", card: "top", period: "all", cat: kind, metric: sort }} />}
              <LinkButton onClick={() => onAll(kind)}>전체 보기 →</LinkButton>
            </span>
          </div>
          <TopSection category={kind} sort={sort} minPlays={minPlays} minMonths={minMonths} query={query} onOpen={(it) => onOpen(kind, it)} onTarget={onTarget} />
        </section>
      ))}
    </>
  );
}

function TopSection({ category, sort, minPlays, minMonths, query, onOpen, onTarget }: { category: Category; sort: SortMode; minPlays: number; minMonths: number; query: (e?: Record<string, string | number>) => string; onOpen: (i: Item) => void; onTarget: (t: LibraryTarget) => void }) {
  if (sort === "first") return <DiscoveryList cat={category} query={query} onOpen={onTarget} limit={10} />;
  return <TopRows category={category} sort={sort} minPlays={minPlays} minMonths={minMonths} query={query} onOpen={onOpen} />;
}

function TopRows({ category, sort, minPlays, minMonths, query, onOpen }: { category: Category; sort: SortMode; minPlays: number; minMonths: number; query: (e?: Record<string, string | number>) => string; onOpen: (i: Item) => void }) {
  const { rows, total, error } = useRanked(category, sort, minPlays, minMonths, query, false);
  if (error) return <p style={{ color: "#d66" }}>{error}</p>;
  if (total === null) return <Skeleton lines={4} height={44} />;
  if (rows.length === 0) return <p style={{ color: "#888" }}>조건에 맞는 항목이 없습니다. 최소 재생·기간을 낮춰 보세요.</p>;
  return <RankRows rows={rows} category={category} onOpen={onOpen} />;
}


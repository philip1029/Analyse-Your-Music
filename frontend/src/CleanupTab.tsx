import { useCallback, useEffect, useState, type ReactNode } from "react";
import { BASE_URL } from "./config";
import { CAT, MUTED } from "./theme";
import { MissingCovers } from "./CoverFix";
import { AlbumRegistry } from "./AlbumRegistry";
import { MissingArtists } from "./ArtistFix";
import { MergeArtists } from "./ArtistMerge";
import { MergeTitles } from "./TitleMerge";
import { AlbumYearEditor } from "./AlbumYearEditor";

// 데이터 구역의 "기록 정리" 탭: 흩어져 있던 정리 도구(병합 / 앨범 이름 맞추기 / 아티스트 누락 / 커버 / 연도 / 태그)를 한 곳에 모은다.
// 도구 컴포넌트는 그대로 쓰고(쓰기 로직은 각 도구 안에 있다) 이 파일은 위치와 "정리할 것" 개수만 다룬다.

export type CleanupSub = "merge" | "registry" | "artists" | "covers" | "years" | "tags";

// null = 아직 모르거나 조회 실패 (표시하지 않는다)
export type CleanupCounts = { artists: number | null; covers: number | null; registry: number | null; years: number | null };

const COUNT_LABEL: { key: keyof CleanupCounts; sub: CleanupSub; label: string }[] = [
  { key: "artists", sub: "artists", label: "아티스트 누락" },
  { key: "covers", sub: "covers", label: "커버 없음" },
  { key: "registry", sub: "registry", label: "이름 미등록" },
  { key: "years", sub: "years", label: "연도 없음" },
];

export function cleanupTotal(counts: CleanupCounts | null): number {
  if (!counts) return 0;
  return COUNT_LABEL.reduce((sum, c) => sum + (counts[c.key] ?? 0), 0);
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

// 기존 API 4개로 개수를 센다 (전체 기록 기준, 기간 선택과 무관). 도구 안에서 저장한 뒤에는 reload 로 다시 센다.
export function useCleanupCounts(): { counts: CleanupCounts | null; reload: () => void } {
  const [counts, setCounts] = useState<CleanupCounts | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    const get = (path: string) => fetch(`${BASE_URL}${path}`).then((r) => r.json()).catch(() => null);
    // 앱을 처음 열 때 다른 요청들과 겹치지 않게 잠깐 뒤에 센다
    const timer = setTimeout(() => {
      Promise.all([
        get("/api/artist-missing?limit=1"),
        get("/api/cover-missing"),
        get("/api/album-registry?state=unregistered&limit=1"),
        get("/api/album-years/albums?unknown=true&limit=1"),
      ]).then(([a, c, r, y]) => {
        if (!alive) return;
        setCounts({
          artists: num(a?.total_groups),
          covers: Array.isArray(c?.missing) ? c.missing.length : null,
          registry: num(r?.counts?.unregistered),
          years: num(y?.total),
        });
      });
    }, tick === 0 ? 1200 : 0);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { counts, reload };
}

// 데이터 구역 맨 위 "정리할 것" 요약. 0 인 항목은 숨기고, 전부 0 이면 아무것도 그리지 않는다.
export function CleanupSummary({ counts, onPick }: { counts: CleanupCounts | null; onPick: (sub: CleanupSub) => void }) {
  if (!counts || cleanupTotal(counts) === 0) return null;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap", margin: "0.4rem 0 1rem", textAlign: "left" }}>
      <strong style={{ fontSize: "0.9rem", marginRight: "0.3rem" }}>정리할 것</strong>
      {COUNT_LABEL.filter((c) => (counts[c.key] ?? 0) > 0).map((c) => (
        <button key={c.key} onClick={() => onPick(c.sub)} title={`${c.label} 정리하러 가기`} style={{ padding: "0.25rem 0.8rem", fontSize: "0.85rem" }}>
          {c.label} <b className="num">{(counts[c.key] ?? 0).toLocaleString()}</b>
        </button>
      ))}
    </div>
  );
}

const SUBS: { id: CleanupSub; label: string; desc: string; count?: keyof CleanupCounts }[] = [
  { id: "merge", label: "병합", desc: "이름이 다르게 적힌 같은 아티스트·앨범·곡을 하나로 합쳐요" },
  { id: "registry", label: "앨범 이름 맞추기", desc: "MusicBrainz 에 등록된 이름과 다른 앨범을 찾아 이름을 바꿔요", count: "registry" },
  { id: "artists", label: "아티스트 누락", desc: "아티스트가 비어 있는 기록을 직접 채워요", count: "artists" },
  { id: "covers", label: "커버", desc: "자동으로 못 찾은 커버를 직접 지정해요", count: "covers" },
  { id: "years", label: "연도", desc: "앨범 발매연도를 직접 입력·수정해요", count: "years" },
  { id: "tags", label: "태그", desc: "아티스트별 장르 태그를 확인해요" },
];

export function CleanupTab({ sub, onSub, counts, tagsPanel, onChanged }: { sub: CleanupSub; onSub: (s: CleanupSub) => void; counts: CleanupCounts | null; tagsPanel: ReactNode; onChanged: () => void }) {
  // 병합 화면: 아티스트 / 앨범 / 곡 (아티스트 병합에서 "앨범 이름 맞추기"로 넘어가는 연결도 그대로)
  const [mergeTarget, setMergeTarget] = useState<"artist" | "album" | "track">("artist");
  const [mergeArtist, setMergeArtist] = useState("");
  const current = SUBS.find((s) => s.id === sub)!;

  return (
    <div style={{ textAlign: "left" }}>
      <div className="aym-seg scroll" role="group" aria-label="기록 정리 도구" style={{ marginBottom: "0.5rem" }}>
        {SUBS.map((s) => {
          const n = s.count ? counts?.[s.count] ?? 0 : 0;
          return (
            <button key={s.id} aria-pressed={sub === s.id} onClick={() => onSub(s.id)}>
              {s.label}
              {n > 0 && <span className="num" style={{ marginLeft: 6, opacity: 0.7 }}>{n.toLocaleString()}</span>}
            </button>
          );
        })}
      </div>
      <p style={{ color: MUTED, fontSize: "0.82rem", margin: "0 0 1rem" }}>{current.desc}</p>

      {sub === "merge" && (
        <>
          <div className="aym-seg" role="group" aria-label="병합 대상" style={{ marginBottom: "1rem" }}>
            {(["artist", "album", "track"] as const).map((k) => (
              <button key={k} aria-pressed={mergeTarget === k} onClick={() => setMergeTarget(k)}>
                <i aria-hidden style={{ display: "inline-block", width: 7, height: 7, borderRadius: "50%", background: CAT[k].main, marginRight: 7 }} />
                {k === "artist" ? "아티스트" : k === "album" ? "앨범" : "곡"}
              </button>
            ))}
          </div>
          {mergeTarget === "artist" ? (
            <MergeArtists onPair={(a) => { setMergeTarget("album"); setMergeArtist(a); }} />
          ) : (
            <MergeTitles
              key={`${mergeTarget}|${mergeArtist}`}
              kind={mergeTarget}
              initialArtist={mergeArtist}
              onOtherKind={(k, a) => { setMergeTarget(k); setMergeArtist(a); }}
            />
          )}
        </>
      )}
      {sub === "registry" && <AlbumRegistry />}
      {sub === "artists" && <MissingArtists />}
      {sub === "covers" && <MissingCovers />}
      {sub === "years" && <AlbumYearEditor onChanged={onChanged} />}
      {sub === "tags" && tagsPanel}
    </div>
  );
}

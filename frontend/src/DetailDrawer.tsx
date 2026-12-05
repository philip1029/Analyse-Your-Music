import { useEffect, useRef, useState } from "react";
import { AlbumView, ArtistView, TrackView, itemTarget } from "./DetailViews";
import { targetToHash, type DetailTarget } from "./detail";

// 곡·앨범·아티스트 상세를 페이지 위에 덮어 보여 주는 서랍. 데스크톱은 오른쪽 패널(480px), 폰 폭(768px 미만)은 전체 화면 시트.
// 닫으면 보던 자리 그대로다 (페이지를 스크롤하거나 이동시키지 않는다).

const KIND_LABEL = { artist: "아티스트", album: "앨범", track: "곡" } as const;

function useMedia(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

// 서랍은 보통 z-index 200 이고, Replay(900, 클래스로 스타일) 위에서 열릴 때만 950 으로 올라간다.
const DRAWER_Z = 200;
const DRAWER_Z_OVER_STORY = 950;
const drawerZ = () => (document.querySelector(".aym-story-back") ? DRAWER_Z_OVER_STORY : DRAWER_Z);

// 서랍보다 위에 떠 있는 전체 화면 창(공유 1000, 커버 지정 1100)이 있는지. Replay 는 서랍이 그 위로 올라오므로 세지 않는다.
function anotherModalOpen(selfZ: number) {
  return Array.from(document.querySelectorAll<HTMLElement>('[style*="position: fixed"]')).some((el) => Number(el.style.zIndex) > selfZ);
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function DetailDrawer({
  target,
  depth,
  query,
  onOpen,
  onBack,
  onClose,
}: {
  target: DetailTarget | null;
  depth: number;
  query: (e?: Record<string, string | number>) => string;
  onOpen: (t: DetailTarget) => void;
  onBack: () => void;
  onClose: () => void;
}) {
  const open = target !== null;
  const phone = useMedia("(max-width: 767px)");
  const panel = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [entered, setEntered] = useState(false);
  const key = target ? targetToHash(target) : "";

  // 열릴 때: 눌렀던 요소를 기억하고 서랍으로 포커스를 옮긴다. 닫힐 때: 그 요소로 포커스를 돌려준다. 본문 스크롤은 잠근다.
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    panel.current?.focus({ preventScroll: true });
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const raf = requestAnimationFrame(() => setEntered(true));
    return () => {
      cancelAnimationFrame(raf);
      setEntered(false);
      document.body.style.overflow = overflow;
      if (prev && document.contains(prev)) prev.focus({ preventScroll: true });
    };
  }, [open]);

  // 서랍 안에서 다른 대상으로 이동하면 스크롤을 맨 위로
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [key]);

  // Esc 로 닫기 + Tab 이 서랍 밖으로 나가지 않게
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        // 서랍 위에 뜬 다른 창(커버 지정·공유 등)이 있으면 Esc 는 그 창만 닫는다
        if (anotherModalOpen(drawerZ())) return;
        onClose();
      } else if (e.key === "Tab" && panel.current && !anotherModalOpen(drawerZ())) {
        const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE));
        if (items.length === 0) return;
        const first = items[0];
        const last = items[items.length - 1];
        const active = document.activeElement;
        if (!panel.current.contains(active) || (e.shiftKey && (active === first || active === panel.current))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && active === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!target) return null;

  const z = drawerZ();
  const title = `${KIND_LABEL[target.kind]} 상세: ${target.name}`;
  const slide = "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)";

  return (
    <div
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      style={{ position: "fixed", inset: 0, zIndex: z, background: phone ? "transparent" : "rgba(0,0,0,0.5)", opacity: entered || phone ? 1 : 0, transition: "opacity 200ms ease-out" }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        style={{
          position: "absolute",
          top: 0,
          right: 0,
          bottom: 0,
          width: phone ? "100%" : 480,
          maxWidth: "100%",
          display: "flex",
          flexDirection: "column",
          background: "var(--bg)",
          borderLeft: phone ? "none" : "1px solid var(--line)",
          boxShadow: phone ? "none" : "-20px 0 60px rgba(0,0,0,0.5)",
          outline: "none",
          textAlign: "left",
          transform: entered ? "translateX(0)" : "translateX(24px)",
          transition: slide,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", padding: "0.7rem 1rem", borderBottom: "1px solid var(--line)", flexShrink: 0 }}>
          {depth > 1 && (
            <button onClick={onBack} aria-label="이전 상세로">
              ← 뒤로
            </button>
          )}
          <span style={{ flex: 1, color: "var(--text-3)", fontSize: "0.78rem", fontWeight: 700, letterSpacing: "0.03em", textTransform: "uppercase" }}>{KIND_LABEL[target.kind]}</span>
          <button onClick={onClose} aria-label="상세 닫기" title="닫기 (Esc)" style={{ padding: "0.3rem 0.7rem" }}>
            ✕
          </button>
        </div>
        <div ref={scroller} style={{ flex: 1, overflowY: "auto", overscrollBehavior: "contain", padding: "1.1rem 1.1rem 2rem" }}>
          {target.kind === "artist" && <ArtistView key={key} name={target.name} query={query} onOpen={(k, i) => onOpen(itemTarget(k, i))} />}
          {target.kind === "album" && (
            <AlbumView
              key={key}
              name={target.name}
              artist={target.artist}
              query={query}
              onOpen={(k, i, scope) => onOpen(itemTarget(k, i, scope))}
              onArtist={(n) => onOpen({ kind: "artist", name: n })}
            />
          )}
          {target.kind === "track" && (
            <TrackView
              key={key}
              name={target.name}
              artist={target.artist}
              album={target.album ?? null}
              query={query}
              onArtist={(n) => onOpen({ kind: "artist", name: n })}
              onAlbum={(n, a) => onOpen({ kind: "album", name: n, artist: a })}
            />
          )}
        </div>
      </div>
    </div>
  );
}

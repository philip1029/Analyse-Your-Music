import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

// 곡·앨범·아티스트 상세를 여는 공용 진입점.
// 앱 어디서나 useDetail() 이 돌려주는 openDetail(...) 하나로 연다. 상세는 오른쪽 서랍(DetailDrawer.tsx)에 뜨고,
// 열린 대상은 주소 해시에 담겨서 브라우저(폰) 뒤로 가기·새로고침이 자연스럽게 동작한다.
//   #/artist/<이름>
//   #/album/<아티스트>/<앨범>
//   #/track/<아티스트>/<곡>[/<앨범>]      (앨범이 있으면 "그 앨범에서 들은 기록만")
// 각 부분은 encodeURIComponent, 아티스트·앨범이 없으면 빈 칸. 키는 (아티스트, 이름, 앨범)이라 동명이인·같은 제목 다른 앨범이 섞이지 않는다.

export type DetailTarget =
  | { kind: "artist"; name: string }
  | { kind: "album"; name: string; artist: string | null }
  | { kind: "track"; name: string; artist: string | null; album?: string | null };

type OpenDetail = (t: DetailTarget) => void;

const DetailContext = createContext<OpenDetail>(() => {});
export const DetailProvider = DetailContext.Provider;
export const useDetail = (): OpenDetail => useContext(DetailContext);

const enc = (s: string | null | undefined) => encodeURIComponent(s ?? "");
const dec = (s: string | undefined) => (s ? decodeURIComponent(s) : null);

export function targetToHash(t: DetailTarget): string {
  if (t.kind === "artist") return `#/artist/${enc(t.name)}`;
  if (t.kind === "album") return `#/album/${enc(t.artist)}/${enc(t.name)}`;
  return `#/track/${enc(t.artist)}/${enc(t.name)}${t.album ? `/${enc(t.album)}` : ""}`;
}

export function hashToTarget(hash: string): DetailTarget | null {
  const m = /^#\/(artist|album|track)\/(.*)$/.exec(hash);
  if (!m) return null;
  try {
    const p = m[2].split("/");
    if (m[1] === "artist") {
      const name = dec(p[0]);
      return p.length === 1 && name ? { kind: "artist", name } : null;
    }
    if (m[1] === "album") {
      const name = dec(p[1]);
      return p.length === 2 && name ? { kind: "album", name, artist: dec(p[0]) } : null;
    }
    const name = dec(p[1]);
    return (p.length === 2 || p.length === 3) && name ? { kind: "track", name, artist: dec(p[0]), album: dec(p[2]) } : null;
  } catch {
    return null; // 잘못된 % 인코딩
  }
}

type HistState = { aymDetail?: number } | null;

const cleanUrl = () => window.history.replaceState(null, "", window.location.pathname + window.location.search);

/** 서랍이 열려 있는 상태. 해시가 기준이다: 열기·이동은 pushState 로 쌓고, 뒤로/앞으로(popstate)는 해시에서 다시 읽는다. */
export function useDetailState() {
  const [target, setTarget] = useState<DetailTarget | null>(() => hashToTarget(window.location.hash));
  // 서랍이 쌓은 기록 수 (각 기록의 history.state.aymDetail 에 번호를 적어 둬서 뒤로/앞으로 때도 맞춘다)
  const [depth, setDepth] = useState(0);
  const targetRef = useRef(target);
  targetRef.current = target;
  // 새로고침으로 해시에서 바로 열린 서랍은 앞쪽에 되돌아갈 "닫힌" 기록이 없다 → 닫을 때 해시만 지운다
  const fromHash = useRef(target !== null);
  const closing = useRef(false);

  useEffect(() => {
    const onPop = (e: PopStateEvent) => {
      const t = hashToTarget(window.location.hash);
      if (closing.current && t && fromHash.current) {
        // 해시로 열렸던 첫 기록까지 되돌아왔다 → 해시를 지우고 닫는다
        closing.current = false;
        cleanUrl();
        fromHash.current = false;
        setTarget(null);
        setDepth(0);
        return;
      }
      closing.current = false;
      setTarget(t);
      setDepth(t ? ((e.state as HistState)?.aymDetail ?? 0) : 0);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const open = useCallback((t: DetailTarget) => {
    const hash = targetToHash(t);
    if (targetRef.current && window.location.hash === hash) return; // 같은 대상을 연속으로 열면 기록을 늘리지 않는다
    const next = targetRef.current ? (window.history.state as HistState)?.aymDetail ?? 0 : 0;
    window.history.pushState({ aymDetail: next + 1 } satisfies HistState, "", hash);
    setTarget(t);
    setDepth(next + 1);
  }, []);

  /** 서랍 안에서 한 단계 뒤로 (브라우저 뒤로 가기와 같다) */
  const back = useCallback(() => window.history.back(), []);

  /** 닫기: 서랍이 쌓은 기록만큼 되돌아가서, 열기 전의 주소·스크롤 자리 그대로 둔다 */
  const close = useCallback(() => {
    const n = (window.history.state as HistState)?.aymDetail ?? 0;
    if (n > 0) {
      closing.current = true;
      window.history.go(-n);
    } else {
      cleanUrl();
      fromHash.current = false;
      setTarget(null);
      setDepth(0);
    }
  }, []);

  return { target, depth, open, back, close };
}

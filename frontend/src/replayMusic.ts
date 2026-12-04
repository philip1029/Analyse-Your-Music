// Replay 배경 음악: 슬라이드마다 정해진 곡의 30초 미리듣기(Deezer, 서버 /api/track-preview)를 부드럽게 바꿔 가며 틀고, 같은 곡이 이어지면 끊지 않는다.
import { useEffect, useRef, useState } from "react";
import { BASE_URL } from "./config";

export type Music = { artist: string; track: string; album?: string | null };      // album = 같은 곡이 여러 앨범에 있을 때 내 앨범의 것을 고르는 단서

const STORE_KEY = "aym-replay-music";
const VOLUME = 0.5;
const FADE_MS = 700;

export const musicKey = (m?: Music | null) => (m ? `${m.artist}\t${m.track}` : "");

export function readMusicOn(): boolean {
  try {
    return localStorage.getItem(STORE_KEY) !== "off";
  } catch {
    return true;
  }
}
export function saveMusicOn(on: boolean) {
  try {
    localStorage.setItem(STORE_KEY, on ? "on" : "off");
  } catch {
    /* 저장이 막힌 환경이면 이번만 적용한다 */
  }
}

// 곡마다 한 번만 묻는다 (실패하면 다음에 다시 묻도록 지운다). 못 찾은 곡은 null.
const urls = new Map<string, Promise<string | null>>();
export function previewUrl(m: Music): Promise<string | null> {
  const k = musicKey(m);
  let p = urls.get(k);
  if (!p) {
    p = fetch(`${BASE_URL}/api/track-preview?artist=${encodeURIComponent(m.artist)}&track=${encodeURIComponent(m.track)}&album=${encodeURIComponent(m.album ?? "")}`)
      .then((r) => r.json())
      .then((d) => (d && typeof d.url === "string" ? d.url : null))
      .catch(() => {
        urls.delete(k);
        return null;
      });
    urls.set(k, p);
  }
  return p;
}

type Fading = HTMLAudioElement & { _fade?: number };
function fadeTo(a: Fading, to: number, done?: () => void) {
  window.clearInterval(a._fade);
  const from = a.volume;
  const steps = Math.max(1, Math.round(FADE_MS / 40));
  let i = 0;
  a._fade = window.setInterval(() => {
    i++;
    a.volume = Math.min(1, Math.max(0, from + ((to - from) * i) / steps));
    if (i >= steps) {
      window.clearInterval(a._fade);
      done?.();
    }
  }, 40);
}

// 지금 틀고 있는 곡을 돌려준다 (못 틀면 null). hold = 길게 눌러 멈춘 동안.
export function useReplayMusic(music: Music | undefined, on: boolean, hold: boolean): Music | null {
  const cur = useRef<Fading | null>(null);
  const holdRef = useRef(hold);
  holdRef.current = hold;
  const [now, setNow] = useState<Music | null>(null);
  const key = on ? musicKey(music) : "";

  useEffect(() => {
    const old = cur.current;
    cur.current = null;
    if (old) fadeTo(old, 0, () => old.pause());
    setNow(null);
    if (!key || !music) return;
    let cancelled = false;
    previewUrl(music).then((url) => {
      if (cancelled || !url) return;
      const a: Fading = new Audio(url);
      a.loop = true;
      a.volume = 0;
      a.play()
        .then(() => {
          if (cancelled) {
            a.pause();
            return;
          }
          cur.current = a;
          setNow(music);
          if (holdRef.current) a.pause();
          else fadeTo(a, VOLUME);
        })
        .catch(() => {});                              // 브라우저가 자동 재생을 막으면 조용히 건너뛴다
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    const a = cur.current;
    if (!a) return;
    if (hold) a.pause();
    else if (a.paused) a.play().catch(() => {});
  }, [hold, now]);

  useEffect(
    () => () => {
      const a = cur.current;
      if (a) {
        window.clearInterval(a._fade);
        a.pause();
      }
      cur.current = null;
    },
    [],
  );
  return now;
}

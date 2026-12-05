// Replay 배경 음악: 슬라이드마다 정해진 곡의 30초 미리듣기(Deezer, 서버 /api/track-preview)를 부드럽게 바꿔 가며 틀고, 같은 곡이 이어지면 끊지 않는다.
import { useEffect, useRef, useState } from "react";
import { BASE_URL } from "./config";

export type Music = { artist: string; track: string; album?: string | null };      // album = 같은 곡이 여러 앨범에 있을 때 내 앨범의 것을 고르는 단서

const STORE_KEY = "aym-replay-music";
const VOLUME = 0.5;
const FADE_MS = 400;               // 곡이 바뀔 때 앞 곡이 줄고 새 곡이 커지는 시간 (길면 넘어가는 게 굼뜨게 느껴진다)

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

// 곡 파일을 미리 받아 둔다: 슬라이드가 바뀐 뒤에 받기 시작하면 소리가 늦게 나온다.
const audios = new Map<string, Fading>();
function audioFor(url: string): Fading {
  let a = audios.get(url);
  if (!a) {
    a = new Audio();
    a.preload = "auto";
    a.loop = true;
    a.src = url;
    audios.set(url, a);
  }
  return a;
}
export function warmMusic(m: Music) {
  previewUrl(m).then((u) => u && audioFor(u));
}
export function releaseMusic() {                       // Replay 를 닫을 때: 받아 둔 곡을 모두 멈추고 버린다
  audios.forEach((a) => {
    window.clearInterval(a._fade);
    a.pause();
    a.removeAttribute("src");
    a.load();
  });
  audios.clear();
}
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

// 지금 틀고 있는 곡과, 브라우저가 자동 재생을 막았는지를 돌려준다. hold = 길게 눌러 멈춘 동안.
// music 이 없으면(정해진 곡이 없는 슬라이드) 지금 곡을 끊지 않고 이어 간다. 곡을 고르는 건 ReplayStory 의 useSlideMusic.
// 자동 재생이 막히면(Safari 등은 클릭 직후가 아니면 소리를 못 낸다) 곡을 보류해 두고 다음에 화면을 누르거나 키를 누르는 순간 바로 튼다.
export function useReplayMusic(music: Music | undefined, on: boolean, hold: boolean): { now: Music | null; blocked: boolean } {
  const cur = useRef<{ key: string; audio: Fading } | null>(null);
  const gen = useRef(0);
  const holdRef = useRef(hold);
  holdRef.current = hold;
  const pending = useRef<{ m: Music; url: string } | null>(null);
  const [now, setNow] = useState<Music | null>(null);
  const [blocked, setBlocked] = useState(false);
  const key = on ? musicKey(music) : "";

  // 곡을 튼다 (성공하면 true). 앞 곡은 서서히 줄인다.
  const begin = async (m: Music, url: string): Promise<boolean> => {
    const mk = musicKey(m);
    if (cur.current?.key === mk) return true;              // 이미 그 곡을 틀고 있다
    const my = ++gen.current;
    const a = audioFor(url);
    window.clearInterval(a._fade);
    try {
      a.currentTime = 0;
    } catch {
      /* 아직 받는 중이면 처음부터 재생된다 */
    }
    a.volume = 0;
    try {
      await a.play();
    } catch {
      return false;                                         // 자동 재생이 막혔다
    }
    if (my !== gen.current) {
      a.pause();
      return true;
    }
    const old = cur.current;
    cur.current = { key: mk, audio: a };
    if (old && old.audio !== a) fadeTo(old.audio, 0, () => old.audio.pause());
    setNow(m);
    if (holdRef.current) a.pause();
    else fadeTo(a, VOLUME);
    return true;
  };

  const stop = () => {
    gen.current++;
    pending.current = null;
    setBlocked(false);
    const old = cur.current;
    cur.current = null;
    if (old) fadeTo(old.audio, 0, () => old.audio.pause());
    setNow(null);
  };

  useEffect(() => {
    if (!on) stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on]);

  useEffect(() => {
    if (!key || !music) return;
    let cancelled = false;
    (async () => {
      const url = await previewUrl(music);
      if (cancelled || !url) return;
      if (await begin(music, url)) {
        pending.current = null;
        setBlocked(false);
      } else if (!cancelled) {
        pending.current = { m: music, url };
        setBlocked(true);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  // 막혔을 때: 사용자가 화면을 누르거나 키를 누르는 순간(= 재생이 허용되는 순간) 보류해 둔 곡을 튼다
  useEffect(() => {
    if (!blocked) return;
    const retry = () => {
      const p = pending.current;
      if (!p) return;
      begin(p.m, p.url).then((ok) => {
        if (ok && pending.current === p) {
          pending.current = null;
          setBlocked(false);
        }
      });
    };
    window.addEventListener("pointerdown", retry);
    window.addEventListener("keydown", retry);
    return () => {
      window.removeEventListener("pointerdown", retry);
      window.removeEventListener("keydown", retry);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocked]);

  useEffect(() => {
    const a = cur.current?.audio;
    if (!a) return;
    if (hold) a.pause();
    else if (a.paused) a.play().catch(() => {});
  }, [hold, now]);

  useEffect(
    () => () => {
      gen.current++;
      cur.current = null;
      releaseMusic();
    },
    [],
  );
  return { now, blocked };
}

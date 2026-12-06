import { useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { invalidateCover } from "./Cover";

// 앨범 상세의 "고급": 이 앨범에 맞는 MusicBrainz 앨범(release group)을 직접 지정한다.
// 이름 검색이 엉뚱한 앨범을 잡을 때(제목이 같은 앨범이 여럿일 때 등) 주소나 ID 를 적으면, 그 앨범의 커버와 발매 연도를 그 ID 로 정한다.
// 저장은 서버(data/rules/album_mbid.txt)가 하고, 적용할 때 MusicBrainz 에서 그 ID 를 한 번 확인한다.

type Info = { title: string; artist: string; type: string | null; year: number | null };
type Result = { ok?: boolean; error?: string; mbid?: string | null; info?: Info | null; year?: number | null; year_src?: string | null; cover_url?: string | null };

const mbUrl = (id: string) => `https://musicbrainz.org/release-group/${id}`;

export function MbidEditor({ artist, album, onChanged }: { artist: string; album: string; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const q = new URLSearchParams({ artist, album });
    fetch(`${BASE_URL}/api/album-mbid?${q}`).then((r) => r.json()).then((d) => setCurrent(d.mbid ?? null)).catch(() => {});
  }, [open, artist, album]);

  const send = async (mbid: string | null) => {
    setBusy(true);
    setMsg(null);
    try {
      const r: Result = await (await fetch(`${BASE_URL}/api/album-mbid`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ artist, album, mbid }),
      })).json();
      if (r.error || !r.ok) return setMsg(r.error ?? "저장하지 못했어요.");
      setCurrent(r.mbid ?? null);
      setText("");
      if (r.mbid && r.info) {
        const parts = [`적용했어요: ${r.info.artist} — ${r.info.title}`, r.info.year ? `(${r.info.year})` : "(발매일 모름)"];
        const notes = [
          r.cover_url ? "" : "이 앨범에는 커버 이미지가 없어서 커버는 그대로예요.",
          r.year_src === "manual" ? `연도는 직접 보정한 ${r.year}년이 우선이에요.` : "",
        ].filter(Boolean);
        setMsg([parts.join(" "), ...notes].join(" "));
      } else {
        setMsg("지정을 지웠어요. 커버·연도는 다음 조회 때 이름 검색으로 다시 정해져요.");
      }
      invalidateCover("album", artist, album);
      onChanged();
    } catch {
      setMsg("서버에 연결하지 못했어요.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ margin: "0.6rem 0 0" }}>
      <button onClick={() => setOpen((v) => !v)} aria-expanded={open} style={{ padding: "0.2rem 0", fontSize: "0.82rem", background: "transparent", color: "var(--text-3)" }}>
        {open ? "▾" : "▸"} 고급 · MusicBrainz 앨범 직접 지정
      </button>
      {open && (
        <div style={{ marginTop: 6, padding: "10px 12px", borderRadius: 10, background: "var(--surface-2)", maxWidth: 560 }}>
          <p className="aym-muted" style={{ margin: "0 0 8px", fontSize: "0.8rem" }}>
            커버나 발매 연도가 엉뚱한 앨범으로 잡히면, MusicBrainz 의 맞는 앨범 페이지 주소(또는 ID)를 적어 주세요.
          </p>
          {current && (
            <p style={{ margin: "0 0 8px", fontSize: "0.85rem" }}>
              지정됨: <a href={mbUrl(current)} target="_blank" rel="noreferrer">{current}</a>{" "}
              <button onClick={() => send(null)} disabled={busy} style={{ padding: "0.15rem 0.6rem", fontSize: "0.8rem" }}>지정 해제</button>
            </p>
          )}
          <div style={{ display: "flex", gap: 6 }}>
            <input type="text" value={text} onChange={(e) => setText(e.target.value)} placeholder="https://musicbrainz.org/release-group/…" aria-label="MusicBrainz 앨범 주소 또는 ID" style={{ flex: 1, minWidth: 0 }} />
            <button onClick={() => send(text)} disabled={busy || !text.trim()} style={{ padding: "0.25rem 0.8rem", fontSize: "0.85rem" }}>{busy ? "확인 중…" : "적용"}</button>
          </div>
          {msg && <p role="status" style={{ margin: "8px 0 0", fontSize: "0.82rem", color: "var(--text-2)" }}>{msg}</p>}
        </div>
      )}
    </div>
  );
}

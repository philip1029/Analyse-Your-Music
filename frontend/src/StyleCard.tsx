import { useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { Num } from "./motion";
import { useDetail } from "./detail";

// 요약 구역의 "청취 스타일": 위쪽에서 고른 기간(전체·연·월·직접 입력)을 규칙으로 요약한다 (AI 없음, 곡의 템포 같은 소리 분석도 없음).
// 판정과 기준값은 서버(analysis/period_report.py)에 있고, 여기서는 받은 값을 보여 주기만 한다.

type Trait = { key: string; name: string; value: number; verdict: string | null; text: string };
type Style = {
  kind: string;
  scrobbles: number;
  days: number;
  active_days: number;
  streak: { days: number; start: string | null; end: string | null };
  discoveries: { artists: number; tracks: number; top: { name: string; count: number }[] } | null;
  taste: { ready: boolean; title: string | null; persona: string | null; traits: Trait[]; novel_trait?: string };
};

const dayKo = (iso: string) => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8, 10))}일`;

export function StyleCard({ query, rangeLabel }: { query: (extra?: Record<string, string | number>) => string; rangeLabel: string }) {
  const [data, setData] = useState<Style | null>(null);
  const openDetail = useDetail();
  const qs = query();

  useEffect(() => {
    let cancelled = false;
    fetch(`${BASE_URL}/api/report/style${qs}`)
      .then((r) => r.json())
      .then((d) => !cancelled && setData(d && !d.error ? d : null))
      .catch(() => !cancelled && setData(null));
    return () => {
      cancelled = true;
    };
  }, [qs]);

  if (!data) return null;
  const t = data.taste;
  const d = data.discoveries;
  const facts: { label: string; value: React.ReactNode; sub?: React.ReactNode }[] = [];
  if (data.streak.days >= 2 && data.streak.start && data.streak.end) facts.push({ label: "가장 긴 연속 청취", value: <><Num value={data.streak.days} />일</>, sub: `${dayKo(data.streak.start)} ~ ${dayKo(data.streak.end)}` });
  facts.push({ label: "들은 날", value: <><Num value={data.active_days} /> / {data.days}일</> });
  if (d && d.artists > 0) facts.push({ label: "처음 만난 아티스트", value: <><Num value={d.artists} />명</>, sub: d.top.slice(0, 3).map((a, i) => (
    <span key={a.name}>
      {i > 0 && " · "}
      <span role="button" tabIndex={0} title="아티스트 상세 보기" onClick={() => openDetail({ kind: "artist", name: a.name })} onKeyDown={(e) => e.key === "Enter" && openDetail({ kind: "artist", name: a.name })} style={{ cursor: "pointer", textDecoration: "underline dotted", textUnderlineOffset: 3 }}>{a.name}</span>
    </span>
  )) });
  if (d && d.tracks > 0) facts.push({ label: "처음 들은 곡", value: <><Num value={d.tracks} />곡</> });

  return (
    <>
      <div className="aym-h3">
        <h3>청취 스타일</h3>
        <span>{rangeLabel}의 청취 기록을 규칙으로 요약했어요</span>
      </div>
      <div className="aym-panel" style={{ display: "grid", gap: "1.2rem" }}>
        {t.ready && t.title ? (
          <>
            <div>
              <div className="aym-rise" style={{ fontSize: "clamp(1.7rem, 4.2vw, 2.4rem)", fontWeight: 900, letterSpacing: "-0.035em", lineHeight: 1.2 }}>{t.title}</div>
              <div style={{ color: "var(--text-2)", marginTop: 4 }}>{[t.persona, t.novel_trait].filter(Boolean).join(" · ")}</div>
            </div>
            <div style={{ display: "grid", gap: "0.7rem" }}>
              {t.traits.map((x) => (
                <div key={x.key} title={x.text} style={{ display: "grid", gridTemplateColumns: "minmax(5.5rem, 8rem) 1fr minmax(5rem, 9rem)", alignItems: "center", gap: "0.8rem", fontSize: "0.9rem" }}>
                  <span style={{ color: "var(--text-2)" }}>{x.name}</span>
                  <span style={{ height: 8, borderRadius: 999, background: "var(--surface-2)", overflow: "hidden" }}>
                    <i className="aym-grow" style={{ display: "block", height: "100%", width: `${Math.round(x.value * 100)}%`, background: "var(--text)", borderRadius: 999 }} />
                  </span>
                  <span style={{ fontWeight: 700, textAlign: "right" }}>{x.verdict} <em style={{ fontStyle: "normal", color: "var(--text-3)", fontWeight: 600 }}>{Math.round(x.value * 100)}%</em></span>
                </div>
              ))}
            </div>
          </>
        ) : (
          <div style={{ color: "var(--text-2)" }}>이 기간에는 재생이 적어서(30회 미만) 스타일을 판정하지 않았어요.</div>
        )}
        <div className="aym-facts" style={{ margin: 0 }}>
          {facts.map((f) => (
            <div className="aym-fact" key={f.label}>
              <small>{f.label}</small>
              <b>{f.value}{f.sub && <em>{f.sub}</em>}</b>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

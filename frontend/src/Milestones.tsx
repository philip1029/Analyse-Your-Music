import { useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { shiftDay, todayStr, useTimeZone } from "./tz";
import { CAT, SCROBBLE_COLOR } from "./theme";
import { etaDate, nextMilestone, untilText, ymd, type Milestone } from "./milestoneRules";

// 요약 구역 숫자 카드 아래의 "다음 이정표" 한 줄 (OverviewCards 가 그린다): 스크로블·청취 시간·아티스트 수가 다음 "딱 떨어지는" 숫자(5,000 · 10,000 · 50,000 …)까지 얼마나 남았고,
// 최근 30일 속도라면 언제쯤 닿는지. 기간 선택과 무관하게 전체 기록 기준이고, 모두 이미 받은 데이터에서 규칙으로 계산한다 (AI 없음).

type Stats = { total_scrobbles: number; unique_artists: number };
type TimeSummary = { total_seconds: number };
type Disc = { artist: { months: string[]; counts: number[] } };

const getJson = <T,>(path: string): Promise<T | null> =>
  fetch(`${BASE_URL}${path}`)
    .then((r) => r.json())
    .then((d) => (d && !d.error ? (d as T) : null))
    .catch(() => null);

type Row = { key: string; label: string; unit: string; color: string; ms: Milestone; fmt: (n: number) => string; paceText: string };

export function Milestones() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [today] = useState(() => new Date());
  const zoneReady = useTimeZone();                          // 서버가 정한 시간대를 알게 된 뒤에 날짜 범위를 만든다

  useEffect(() => {
    if (!zoneReady) return;
    let cancelled = false;
    const end = todayStr();
    const r30 = `start=${shiftDay(end, -29)}&end=${end}`;
    Promise.all([
      getJson<Stats>(`/api/stats`),
      getJson<TimeSummary>(`/api/time/summary`),
      getJson<Stats>(`/api/stats?${r30}`),
      getJson<TimeSummary>(`/api/time/summary?${r30}`),
      getJson<Disc>(`/api/discovery/summary`),
    ]).then(([all, allTime, recent, recentTime, disc]) => {
      if (cancelled || !all) return;
      const out: Row[] = [];

      const playsPerDay = recent ? recent.total_scrobbles / 30 : null;
      out.push({
        key: "scrobbles",
        label: "스크로블",
        unit: "번",
        color: SCROBBLE_COLOR,
        ms: nextMilestone(all.total_scrobbles, playsPerDay),
        fmt: (n) => n.toLocaleString(),
        paceText: playsPerDay ? `하루 ${Math.round(playsPerDay).toLocaleString()}번` : "",
      });

      if (allTime && allTime.total_seconds > 0) {
        const hoursPerDay = recentTime ? recentTime.total_seconds / 3600 / 30 : null;
        out.push({
          key: "hours",
          label: "청취 시간",
          unit: "시간",
          color: CAT.album.main,
          ms: nextMilestone(Math.floor(allTime.total_seconds / 3600), hoursPerDay),
          fmt: (n) => n.toLocaleString(),
          paceText: hoursPerDay ? `하루 ${hoursPerDay.toFixed(1)}시간` : "",
        });
      }

      // 새 아티스트는 마지막 완료된 3개월의 월평균으로 속도를 잡는다 (진행 중인 달은 뺀다)
      let artistsPerDay: number | null = null;
      if (disc) {
        const thisMonth = end.slice(0, 7);
        const { months, counts } = disc.artist;
        const done = months.length && months[months.length - 1] === thisMonth ? counts.slice(0, -1) : counts;
        const last3 = done.slice(-3);
        if (last3.length >= 2) artistsPerDay = last3.reduce((a, b) => a + b, 0) / last3.length / 30.4;
      }
      out.push({
        key: "artists",
        label: "아티스트",
        unit: "명",
        color: CAT.artist.main,
        ms: nextMilestone(all.unique_artists, artistsPerDay),
        fmt: (n) => n.toLocaleString(),
        paceText: artistsPerDay ? `새 아티스트 하루 ${artistsPerDay.toFixed(1)}명` : "",
      });
      setRows(out);
    });
    return () => {
      cancelled = true;
    };
  }, [today, zoneReady]);

  if (!rows || rows.length === 0) return null;

  // 숫자 카드 아래 작은 글씨 한 줄: 항목마다 "다음 목표까지 남은 수 (예상 시점)". 속도를 알 수 없으면 예상은 생략한다.
  return (
    <p className="aym-rise" style={{ color: "var(--text-3)", fontSize: "0.78rem", margin: "0.4rem 0 0", lineHeight: 1.7 }}>
      <b style={{ color: "var(--text-2)", fontWeight: 600 }}>다음 이정표</b> (전체 기록 기준)
      {rows.map((r) => (
        <span key={r.key} title={r.paceText ? `최근 속도: ${r.paceText}` : undefined}>
          {" · "}
          <i style={{ width: 6, height: 6, borderRadius: "50%", background: r.color, display: "inline-block", marginRight: 5, verticalAlign: "middle" }} />
          {r.label} <b className="num" style={{ color: "var(--text-2)", fontWeight: 600 }}>{r.fmt(r.ms.target)}{r.unit}</b>째까지 {r.ms.remaining.toLocaleString()}{r.unit}
          {r.ms.days !== null ? <> ({untilText(r.ms.days)}, {ymd(etaDate(today, r.ms.days))}쯤)</> : null}
        </span>
      ))}
    </p>
  );
}

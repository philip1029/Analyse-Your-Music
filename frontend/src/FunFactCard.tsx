import { useCallback, useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { useDetail, type DetailTarget } from "./detail";

// Overview 의 "Did you know?" 카드: 서버가 조건을 넘는 후보를 모두 주고, 여기서 랜덤으로 하나를 보여 준다.
// 후보가 많은 종류(제목 단어, 마일스톤)가 다른 종류를 밀어내지 않도록 group(종류)을 먼저 고른 뒤 그 안에서 고른다.

// refs: 문장 속에서 눌러 상세를 열 수 있는 이름 (문장에 나오는 순서대로). 서버가 정확한 대상을 함께 준다 — 문장을 읽어서 추측하지 않는다.
type FactRef = { kind: "artist" | "album" | "track"; text: string; name: string; artist?: string | null };
type Fact = { id: string; group: string; icon: string; text: string; refs?: FactRef[] };

const refTarget = (r: FactRef): DetailTarget =>
  r.kind === "artist" ? { kind: "artist", name: r.name } : r.kind === "album" ? { kind: "album", name: r.name, artist: r.artist ?? null } : { kind: "track", name: r.name, artist: r.artist ?? null, album: null };

// 문장을 refs 의 글자 위치에서 잘라, 이름 부분만 눌리는 글자로 만든다 (앞에서부터 차례로 찾는다)
function FactText({ fact, onOpen }: { fact: Fact; onOpen: (t: DetailTarget) => void }) {
  const parts: React.ReactNode[] = [];
  let pos = 0;
  (fact.refs ?? []).forEach((r, i) => {
    const at = fact.text.indexOf(r.text, pos);
    if (at < 0) return;
    const go = () => onOpen(refTarget(r));
    if (at > pos) parts.push(fact.text.slice(pos, at));
    parts.push(
      <span key={i} role="button" tabIndex={0} title="상세 보기" onClick={go} onKeyDown={(e) => e.key === "Enter" && go()} style={{ cursor: "pointer", textDecoration: "underline dotted", textUnderlineOffset: 3 }}>
        {r.text}
      </span>,
    );
    pos = at + r.text.length;
  });
  if (pos < fact.text.length) parts.push(fact.text.slice(pos));
  return <>{parts}</>;
}

const pick = <T,>(xs: T[]): T => xs[Math.floor(Math.random() * xs.length)];

function nextFact(facts: Fact[], current: Fact | null): Fact | null {
  if (!facts.length) return null;
  const groups = [...new Set(facts.map((f) => f.group))];
  const others = groups.filter((g) => g !== current?.group);
  const group = pick(others.length ? others : groups);          // 방금 본 종류는 가능하면 피한다
  const inGroup = facts.filter((f) => f.group === group && f.id !== current?.id);
  return pick(inGroup.length ? inGroup : facts.filter((f) => f.group === group));
}

export function FunFactCard() {
  const [facts, setFacts] = useState<Fact[]>([]);
  const [fact, setFact] = useState<Fact | null>(null);
  const openDetail = useDetail();

  useEffect(() => {
    let cancelled = false;
    fetch(`${BASE_URL}/api/overview/facts`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled || !Array.isArray(d.facts)) return;
        setFacts(d.facts);
        setFact(nextFact(d.facts, null));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const another = useCallback(() => setFact((cur) => nextFact(facts, cur)), [facts]);

  if (!fact) return null;
  return (
    <div className="aym-panel" style={{ margin: "1.6rem 0 0", display: "flex", alignItems: "center", gap: "0.9rem", padding: "16px 20px", borderColor: "rgba(255,202,202,0.28)" }}>
      <div style={{ flexShrink: 0, width: 44, height: 44, borderRadius: 14, background: "var(--surface-2)", display: "grid", placeItems: "center", fontSize: "1.4rem" }} aria-hidden>
        {fact.icon}
      </div>
      <div key={fact.id} className="aym-rise" style={{ flex: 1, minWidth: 0 }}>
        <div style={{ color: "var(--scrobble)", fontSize: "0.75rem", fontWeight: 700, letterSpacing: "0.06em", marginBottom: "0.2rem" }}>DID YOU KNOW?</div>
        <div style={{ fontSize: "1.02rem", lineHeight: 1.5 }}><FactText fact={fact} onOpen={openDetail} /></div>
      </div>
      {facts.length > 1 && (
        <button type="button" onClick={another} title="다른 사실 보기" aria-label="다른 사실 보기" style={{ flexShrink: 0, display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span aria-hidden>↻</span> 다른 사실
        </button>
      )}
    </div>
  );
}

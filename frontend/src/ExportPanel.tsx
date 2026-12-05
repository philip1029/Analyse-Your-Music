import { useEffect, useMemo, useState } from "react";
import { BASE_URL } from "./config";
import { SelectionPicker, useSelection } from "./Selection";

// 데이터 구역의 내보내기: "범위(전체·기간·선택) × 형식(CSV·AI 프롬프트)" 패널 하나.
// 만들어지는 CSV·프롬프트는 예전 "선택한 아티스트·앨범만 내보내기"와 "AI 분석용 프롬프트 생성"과 같은 API 가 같은 요청으로 만든다.
//   - AI 프롬프트 × 전체  : GET /api/ai-prompt (기간 없음)
//   - AI 프롬프트 × 기간  : GET /api/ai-prompt?start&end, 한 해·한 달·한 주면 직전 기간과 비교(/api/ai-prompt/period)를 고를 수 있다
//   - AI 프롬프트 × 선택  : POST /api/selection/prompt (위쪽 기간 적용)
//   - CSV × 선택          : POST /api/selection/csv (위쪽 기간 적용)
//   - CSV × 전체·기간     : 아직 없는 기능이라 쓸 수 없게 둔다.

type Scope = "all" | "period" | "selection";
type Format = "csv" | "prompt";

const SCOPES: { id: Scope; label: string }[] = [
  { id: "all", label: "전체" },
  { id: "period", label: "기간" },
  { id: "selection", label: "선택" },
];

const COMPARE_LABEL = { year: "전년과 비교", month: "직전 달과 비교", week: "직전 주와 비교" } as const;

type Props = {
  query: (extra?: Record<string, string | number>) => string;
  rangeLabel: string;
  promptPeriod: { kind: "year" | "month" | "week"; anchor: string } | null;
};

export function ExportPanel({ query, rangeLabel, promptPeriod }: Props) {
  const sel = useSelection();
  const range = query();                                            // "?start=…&end=…" (위쪽에서 고른 기간, 전체 기간이면 "")
  const hasRange = range !== "";
  const items = sel?.items ?? [];
  const itemsKey = useMemo(() => JSON.stringify({ items }), [items]);

  const [scope, setScope] = useState<Scope>("period");
  const [format, setFormat] = useState<Format>("prompt");
  const [compareWithPrev, setCompareWithPrev] = useState(true);
  const [busy, setBusy] = useState(false);
  const [prompt, setPrompt] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  // 기간을 고르지 않았으면 "기간"은 곧 "전체"다
  const effScope: Scope = scope === "period" && !hasRange ? "all" : scope;
  const csvOk = effScope === "selection";
  const effFormat: Format = format === "csv" && !csvOk ? "prompt" : format;
  const canCompare = effScope === "period" && !!promptPeriod && effFormat === "prompt";
  const noItems = effScope === "selection" && items.length === 0;

  // 범위·형식·기간·비교·담은 항목이 바뀌면 이전 결과는 지운다
  useEffect(() => {
    setPrompt(null);
    setNote(null);
    setError(null);
  }, [effScope, effFormat, range, compareWithPrev, itemsKey]);

  const post = (path: string) =>
    fetch(`${BASE_URL}${path}${range}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: itemsKey });

  const downloadCsv = () => {
    setBusy(true);
    setError(null);
    post("/api/selection/csv")
      .then(async (r) => {
        if (!r.ok) throw new Error(await r.text());
        const url = URL.createObjectURL(await r.blob());
        const a = Object.assign(document.createElement("a"), { href: url, download: "analyse-your-music_selection.csv" });
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      })
      .catch((e) => setError(`CSV 실패: ${e.message}`))
      .finally(() => setBusy(false));
  };

  const makePrompt = () => {
    setBusy(true);
    setNote(null);
    setError(null);
    const request =
      effScope === "selection"
        ? post("/api/selection/prompt")
        : fetch(
            effScope === "all"
              ? `${BASE_URL}/api/ai-prompt`
              : promptPeriod && compareWithPrev
                ? `${BASE_URL}/api/ai-prompt/period?period=${promptPeriod.kind}&anchor=${encodeURIComponent(promptPeriod.anchor)}`
                : `${BASE_URL}/api/ai-prompt${range}`
          );
    request
      .then((r) => r.json())
      .then((d) => {
        if (d.error) {
          setPrompt(null);
          return setError(d.error);
        }
        setPrompt(d.prompt);
        if (d.meta) {
          setNote(`${d.meta.label} · ${d.meta.scrobbles.toLocaleString()}회` + (d.meta.partial ? " · 기록이 일부 기간만 있어요 (일평균 위주로 비교됩니다)" : ""));
        }
      })
      .catch((e) => setError(`프롬프트 실패: ${e.message}`))
      .finally(() => setBusy(false));
  };

  const copy = () => {
    if (!prompt) return;
    navigator.clipboard.writeText(prompt).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  const rangeLine =
    effScope === "all" ? "전체 기간의 기록" : effScope === "period" ? `위쪽에서 고른 기간(${rangeLabel})의 기록` : `담은 항목의 기록${hasRange ? `(위쪽에서 고른 기간 ${rangeLabel} 기준)` : ""}`;

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.8rem 1.4rem", alignItems: "center" }}>
        <div className="aym-seg" role="group" aria-label="내보낼 범위">
          {SCOPES.map((s) => (
            <button key={s.id} aria-pressed={effScope === s.id} disabled={s.id === "period" && !hasRange} onClick={() => setScope(s.id)} title={s.id === "period" && !hasRange ? "위쪽에서 기간을 고르면 쓸 수 있어요" : undefined}>
              {s.label}
            </button>
          ))}
        </div>
        <div className="aym-seg" role="group" aria-label="내보낼 형식">
          <button aria-pressed={effFormat === "prompt"} onClick={() => setFormat("prompt")}>AI 프롬프트</button>
          <button aria-pressed={effFormat === "csv"} disabled={!csvOk} onClick={() => setFormat("csv")} title={csvOk ? undefined : "CSV 는 범위가 ‘선택’일 때만 만들 수 있어요"}>
            CSV
          </button>
        </div>
      </div>
      <p style={{ color: "#999", fontSize: "0.85rem", margin: "0.7rem 0 1rem", lineHeight: 1.6 }}>
        {rangeLine}
        {effFormat === "prompt" ? "를 정리한 프롬프트를 만들어요. 복사해서 ChatGPT나 Claude 같은 AI에게 붙여넣고 취향 분석을 물어보면 됩니다." : "를 CSV 파일로 내려받아요."}
        {!csvOk && " (CSV 는 ‘선택’ 범위에서만 만들 수 있어요.)"}
      </p>

      {effScope === "selection" && (
        <div style={{ marginBottom: "1.2rem" }}>
          <SelectionPicker query={query} />
        </div>
      )}

      {canCompare && promptPeriod && (
        <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", margin: "0 0 1rem", cursor: "pointer", fontSize: "0.9rem" }}>
          <input type="checkbox" checked={compareWithPrev} onChange={(e) => setCompareWithPrev(e.target.checked)} />
          {COMPARE_LABEL[promptPeriod.kind]}하는 프롬프트로 만들기
        </label>
      )}

      <button onClick={effFormat === "csv" ? downloadCsv : makePrompt} disabled={busy || noItems} style={{ padding: "0.5rem 1rem" }}>
        {effFormat === "csv" ? (busy ? "만드는 중..." : "⬇️ CSV 내려받기") : busy ? "생성 중..." : "📋 프롬프트 생성"}
      </button>
      {noItems && <span style={{ color: "#999", fontSize: "0.85rem", marginLeft: "0.7rem" }}>먼저 아티스트·앨범을 담아 주세요.</span>}
      {note && <p style={{ color: "#999", fontSize: "0.85rem", margin: "0.75rem 0 0" }}>{note}</p>}
      {error && <p style={{ color: "#d66", fontSize: "0.85rem", margin: "0.75rem 0 0" }}>{error}</p>}
      {prompt && (
        <div style={{ marginTop: "1rem" }}>
          <textarea readOnly value={prompt} style={{ width: "100%", height: 400, padding: "0.75rem", fontFamily: "monospace", fontSize: "0.8rem", whiteSpace: "pre-wrap", boxSizing: "border-box" }} />
          <button onClick={copy} style={{ padding: "0.5rem 1rem", marginTop: "0.5rem" }}>
            {copied ? "복사됨!" : "📋 클립보드에 복사"}
          </button>
        </div>
      )}
    </div>
  );
}

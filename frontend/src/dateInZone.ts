// 시간대를 받아 "그 시간대의 오늘·이번 달·올해"를 계산하는 순수 함수 (화면·네트워크와 무관, 그래서 단독으로 검증할 수 있다).
// zone 이 비어 있으면 브라우저의 시간대를 쓴다. 날짜 문자열은 항상 YYYY-MM-DD.

/** 이름이 올바른 IANA 시간대면 그대로, 아니면 undefined (브라우저 시간대로 대신한다). */
export function validZone(name?: string | null): string | undefined {
  if (!name) return undefined;
  try {
    new Intl.DateTimeFormat("en-CA", { timeZone: name });
    return name;
  } catch {
    return undefined;
  }
}

/** 그 시각이 zone 에서 어느 날인지 (YYYY-MM-DD). */
export function dayIn(zone: string | undefined, at: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(at);
}

export const monthIn = (zone: string | undefined, at: Date = new Date()): string => dayIn(zone, at).slice(0, 7);
export const yearIn = (zone: string | undefined, at: Date = new Date()): number => Number(dayIn(zone, at).slice(0, 4));

/** 달력 날짜 문자열에 n 일을 더한다 (시간대·서머타임과 무관한 순수 달력 계산). */
export function shiftDay(day: string, n: number): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

// 날짜 기준 시간대. 서버가 통계의 날짜를 가르는 시간대(.env 의 TIMEZONE, 없으면 서버 컴퓨터의 시간대)를 /api/config 로 알려 주고,
// 화면의 "오늘"·"이번 달"·"올해"는 그 시간대로 계산한다 (브라우저와 서버의 시간대가 달라도 같은 날을 가리키게).
// 응답을 받기 전이나 받지 못했을 때는 브라우저의 시간대를 쓴다.
import { useEffect, useState } from "react";
import { BASE_URL } from "./config";
import { dayIn, monthIn, shiftDay, validZone, yearIn } from "./dateInZone";

export { shiftDay };

let zone: string | undefined;
let ready = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((fn) => fn());

export function setTimeZone(name?: string | null) {
  zone = validZone(name);
  ready = true;
  notify();
}

fetch(`${BASE_URL}/api/config`)
  .then((res) => res.json())
  .then((data) => setTimeZone(data?.timezone))
  .catch(() => setTimeZone(null));

export const todayStr = (): string => dayIn(zone);
export const monthKey = (): string => monthIn(zone);
export const currentYear = (): number => yearIn(zone);

/** 시간대를 알게 되면 다시 그리게 한다. 돌려주는 값은 "서버의 시간대를 받았는지(또는 포기했는지)". */
export function useTimeZone(): boolean {
  const [, tick] = useState(0);
  useEffect(() => {
    const fn = () => tick((n) => n + 1);
    listeners.add(fn);
    return () => {
      listeners.delete(fn);
    };
  }, []);
  return ready;
}

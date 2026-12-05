import type { CSSProperties } from "react";

// MusicBrainz 바로가기. 상세 서랍과 기록 정리 화면(앨범 이름 맞추기)이 같이 쓴다.
// 브라우저가 여는 외부 링크일 뿐이라 서버가 MusicBrainz 를 부르지 않는다 (레이트 리밋과 무관).
// MBID 를 알면 그 페이지로, 모르면 검색으로 간다. (지금은 MBID 를 저장해 두는 캐시가 없어서 모두 검색이다)

export type MbType = "artist" | "release_group" | "recording";

export type MbRef = { artist?: string | null; name: string; mbid?: string | null };

const KIND_LABEL: Record<MbType, string> = { artist: "아티스트", release_group: "앨범", recording: "곡" };

export function mbLink(type: MbType, ref: MbRef): string {
  if (ref.mbid) return `https://musicbrainz.org/${type.replace("_", "-")}/${encodeURIComponent(ref.mbid)}`;
  // 아티스트는 이름만, 앨범·곡은 "제목 아티스트" (앨범 이름 맞추기가 쓰던 검색어와 같다)
  const query = type === "artist" ? ref.name : `${ref.name} ${ref.artist ?? ""}`.trim();
  return `https://musicbrainz.org/search?type=${type}&method=indexed&query=${encodeURIComponent(query)}`;
}

// "MusicBrainz ↗": 새 탭 링크. plain 이면 알약 모양 없이 글자만 (기록 정리 화면용)
export function MbLink({ type, label = "MusicBrainz", title, plain = false, style, ...ref }: { type: MbType; label?: string; title?: string; plain?: boolean; style?: CSSProperties } & MbRef) {
  return (
    <a
      className={plain ? undefined : "aym-rym"}
      href={mbLink(type, ref)}
      target="_blank"
      rel="noopener noreferrer"
      title={title ?? `MusicBrainz에서 ‘${ref.name}’ ${KIND_LABEL[type]} ${ref.mbid ? "열기" : "찾기"}`}
      style={style}
      onClick={(e) => e.stopPropagation()}
    >
      {label} <span aria-hidden>↗</span>
    </a>
  );
}

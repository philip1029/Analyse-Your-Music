// 탑스터 이미지 그리기 (docs/topster-plan.md 3-1절). 미리보기와 저장은 같은 함수로 그린다 (칸 크기만 다르다).
// 위쪽 절반은 DOM·상태가 없는 순수 계산(치수·글자 크기·이름 줄)이라 Node 로도 검증할 수 있다.
//  - 커버 격자 그리기(drawCoverGrid)와 행별 이름 블록 그리기(drawNameBlocks)는 따로 함수다.
//  - 커버 위에 글자를 얹거나 커버 밑에 이름을 붙이지 않는다. 이름은 격자 오른쪽 열에만 간다.
//  - 이름 블록은 격자의 행마다 하나, 맨 위를 그 행 커버의 윗선에 맞추고 줄 수는 그 행의 칸 수와 같다.

export type TopsterOptions = {
  names: boolean;
  artist: boolean;
  album: boolean;
  rank: boolean;
  bg: "black" | "white";
  gap: number;                  // 칸 간격: 칸 크기에 대한 % (0~10)
  font: number;                 // 이름 글자 크기: 자동 크기에 대한 % (50~150)
  cell: 200 | 300 | 400;
  title: string;
  show_title: boolean;
  show_user: boolean;
  show_period: boolean;
  show_logo: boolean;
};

export const DEFAULT_OPTIONS: TopsterOptions = {
  names: false, artist: true, album: true, rank: false,
  bg: "black", gap: 1.3, font: 100, cell: 300,
  title: "", show_title: false, show_user: false, show_period: false, show_logo: false,
};

// ---- 기준값 (상수로 드러낸다)
export const GAP_PRESETS: [number, string][] = [[0, "없음"], [1.3, "좁게"], [2.6, "보통"]];   // 칸 크기에 대한 %
export const GAP_MAX = 10;
export const FONT_MIN = 50;
export const FONT_MAX = 150;
export const HEADER_RATIO = 0.3;               // 제목 줄 높이 / 칸 크기
export const LINE_FONT_RATIO = 0.75;           // 글자 크기 / 줄 높이
export const MAX_FONT_LINE_RATIO = 0.95;       // 직접 키워도 글자 크기가 줄 높이를 넘지 않게 (넘으면 윗줄·아랫줄이 겹친다)
export const MAX_FONT_CELL_RATIO = 0.11;       // 칸 수가 적을 때 글자가 너무 커지지 않게 (글자 크기 / 칸 크기)
export const MIN_FONT = 4;
export const MIN_CELL = 40;
export const MAX_CANVAS_PIXELS = 64_000_000;
export const MAX_CANVAS_PIXELS_TOUCH = 16_000_000;     // iPhone Safari 캔버스는 약 1,677만 픽셀(4096²)까지
export const MONO = 'ui-monospace, "SF Mono", Menlo, "Apple SD Gothic Neo", "Noto Sans KR", monospace';
export const SANS = '"Apple SD Gothic Neo","Pretendard","Noto Sans KR",system-ui,sans-serif';

export type NameCell = { artist: string | null; album: string } | null;

export const namesOn = (o: Pick<TopsterOptions, "names" | "artist" | "album">) => o.names && (o.artist || o.album);

export const gapPx = (cell: number, gap: number) => Math.round((cell * Math.min(GAP_MAX, Math.max(0, gap))) / 100);

/**
 * 이름 목록의 글자 크기. 자동 크기 = 줄 높이(칸 크기 / 열 수)에 맞추되 칸 수가 적으면 칸 크기의 일정 비율을 넘지 않는 값이고,
 * scale(%)은 그 자동 크기에 곱한다. 어떤 경우에도 줄 높이를 넘지 않아서 한 블록(열 수 줄)은 행 높이를 넘지 않는다.
 */
export const fontFor = (cell: number, cols: number, scale = 100) => {
  const lineH = cell / cols;
  const auto = Math.min(lineH * LINE_FONT_RATIO, cell * MAX_FONT_CELL_RATIO);
  const s = Math.min(FONT_MAX, Math.max(FONT_MIN, scale)) / 100;
  return Math.max(MIN_FONT, Math.min(auto * s, lineH * MAX_FONT_LINE_RATIO));
};

/** 칸 하나의 이름 줄. 빈 칸은 빈 줄이고(줄 수는 그대로), 번호는 칸 순서(1부터)다. 형식은 `아티스트 - 앨범`. */
export function lineText(cell: NameCell, index: number, o: Pick<TopsterOptions, "artist" | "album" | "rank">): string {
  if (!cell) return "";
  const parts: string[] = [];
  if (o.artist && cell.artist) parts.push(cell.artist);
  if (o.album && cell.album) parts.push(cell.album);
  return `${o.rank ? `${index + 1}. ` : ""}${parts.join(" - ")}`;
}

/** 행마다 이름 줄 목록: 행 r 의 줄 수 = 그 행의 칸 수 (cells 길이가 열 수의 배수가 아니면 마지막 행만 모자란다). */
export function nameBlocks(cells: NameCell[], cols: number, o: Pick<TopsterOptions, "artist" | "album" | "rank">): string[][] {
  const rows: string[][] = [];
  for (let start = 0; start < cells.length; start += cols) {
    rows.push(cells.slice(start, start + cols).map((c, i) => lineText(c, start + i, o)));
  }
  return rows;
}

export type Layout = {
  cols: number;
  rows: number;
  cell: number;
  gap: number;
  headerH: number;
  gridX: number;
  gridY: number;
  gridW: number;
  gridH: number;
  font: number;
  lineH: number;
  listX: number;
  listW: number;
  width: number;
  height: number;
  rowY: number[];
  colX: number[];
};

/** 치수 계산. textW = 이름 열 글자 폭(이름 표시가 꺼져 있으면 0). header = 제목 줄이 있는가. */
export function makeLayout(p: { cols: number; rows: number; cell: number; gap: number; font?: number; header: boolean; textW: number }): Layout {
  const { cols, rows, cell } = p;
  const gap = gapPx(cell, p.gap);
  const font = fontFor(cell, cols, p.font);
  const headerH = p.header ? Math.round(cell * HEADER_RATIO) : 0;
  const gridX = gap;
  const gridY = headerH + gap;
  const gridW = cols * cell + (cols - 1) * gap;
  const gridH = rows * cell + (rows - 1) * gap;
  const pad = Math.round(font * 0.9);
  const withList = p.textW > 0;
  const listX = gridX + gridW + (withList ? pad : 0);
  const listW = withList ? Math.ceil(p.textW) : 0;
  const width = withList ? listX + listW + Math.max(gap, pad) : gridX + gridW + gap;
  const height = gridY + gridH + gap;
  return {
    cols, rows, cell, gap, headerH, gridX, gridY, gridW, gridH, font, lineH: cell / cols, listX, listW, width, height,
    rowY: Array.from({ length: rows }, (_, r) => gridY + r * (cell + gap)),
    colX: Array.from({ length: cols }, (_, c) => gridX + c * (cell + gap)),
  };
}

/** 캔버스 면적이 limit 을 넘으면 칸 크기를 줄인다. 이름 열 폭은 칸 크기에 비례하므로 textPerCell(= textW / cell)로 다시 계산한다. */
export function fitCell(p: { cols: number; rows: number; cell: number; gap: number; font?: number; header: boolean; textPerCell: number; limit: number }): { cell: number; reduced: boolean } {
  let cell = p.cell;
  const area = (c: number) => {
    const L = makeLayout({ ...p, cell: c, textW: p.textPerCell * c });
    return L.width * L.height;
  };
  while (area(cell) > p.limit && cell > MIN_CELL) cell = Math.max(MIN_CELL, Math.floor(cell * 0.95));
  return { cell, reduced: cell < p.cell };
}

// ---------------------------------------------------------------- 그리기

type Ctx = CanvasRenderingContext2D;

export type DrawCell = { empty: boolean; img: HTMLImageElement | null };

export type RenderInput = {
  cols: number;
  rows: number;
  cells: NameCell[];            // 이름 줄용 (null = 빈 칸)
  images: (HTMLImageElement | null)[];
  opts: TopsterOptions;
  cell: number;                 // 이 그림의 칸 크기(px). 미리보기는 작게, 저장은 opts.cell 그대로
  header: { text: string; logo: boolean } | null;
  drawLogo?: (ctx: Ctx, color: string, rightX: number, centerY: number, scale: number) => void;
};

const fg = (o: TopsterOptions) => (o.bg === "black" ? "#ffffff" : "#111111");
const emptyFill = (o: TopsterOptions) => (o.bg === "black" ? "#2e2e32" : "#dcdcdf");

export function ellipsize(ctx: Ctx, text: string, maxW: number): string {
  if (ctx.measureText(text).width <= maxW) return text;
  const chars = Array.from(text);
  let lo = 0, hi = chars.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(chars.slice(0, mid).join("").trimEnd() + "…").width <= maxW) lo = mid;
    else hi = mid - 1;
  }
  return chars.slice(0, lo).join("").trimEnd() + "…";
}

/** 이름 열이 필요한 폭: 가장 긴 줄의 폭. 줄을 자르지 않으므로 이름이 길면 그만큼 이미지가 옆으로 넓어진다 (이름 표시가 꺼져 있으면 0). */
export function measureList(ctx: Ctx, blocks: string[][], font: number): number {
  ctx.save();
  ctx.font = `400 ${font}px ${MONO}`;
  let widest = 0;
  for (const row of blocks) for (const line of row) widest = Math.max(widest, ctx.measureText(line).width);
  ctx.restore();
  return widest;
}

/** 커버 격자: 정사각 칸을 모서리 깎임 없이 꽉 채워(cover) 그린다. 빈 칸은 그리지 않고, 커버가 없는 앨범은 회색 칸이다. */
export function drawCoverGrid(ctx: Ctx, L: Layout, cells: NameCell[], images: (HTMLImageElement | null)[], o: TopsterOptions) {
  cells.forEach((c, i) => {
    if (!c) return;
    const x = L.colX[i % L.cols];
    const y = L.rowY[Math.floor(i / L.cols)];
    if (x === undefined || y === undefined) return;
    const img = images[i];
    if (img && img.width > 0 && img.height > 0) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, L.cell, L.cell);
      ctx.clip();
      const s = Math.max(L.cell / img.width, L.cell / img.height);
      const dw = img.width * s, dh = img.height * s;
      ctx.drawImage(img, x + (L.cell - dw) / 2, y + (L.cell - dh) / 2, dw, dh);
      ctx.restore();
    } else {
      ctx.fillStyle = emptyFill(o);
      ctx.fillRect(x, y, L.cell, L.cell);
    }
  });
}

/** 행별 이름 블록: 행 r 의 블록 맨 윗줄을 그 행 커버의 윗선에 맞추고, 줄 높이는 일정하다. 한 줄은 한 앨범, 줄바꿈도 자르기도 없이 이름 전체를 한 줄로 쓴다 (열 폭이 가장 긴 줄에 맞춰져 있다). */
export function drawNameBlocks(ctx: Ctx, L: Layout, blocks: string[][], o: TopsterOptions) {
  ctx.save();
  ctx.font = `400 ${L.font}px ${MONO}`;
  ctx.fillStyle = fg(o);
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  blocks.forEach((lines, r) => {
    const top = L.rowY[r];
    if (top === undefined) return;
    lines.forEach((line, i) => {
      if (line) ctx.fillText(line, L.listX, top + i * L.lineH + L.lineH / 2);
    });
  });
  ctx.restore();
}

function drawHeader(ctx: Ctx, L: Layout, h: NonNullable<RenderInput["header"]>, o: TopsterOptions, drawLogo?: RenderInput["drawLogo"]) {
  const size = Math.max(8, Math.round(L.headerH * 0.4));
  const cy = L.headerH / 2 + L.gap / 2;
  let rightX = L.width - Math.max(L.gap, 8);
  if (h.logo && drawLogo) {
    drawLogo(ctx, fg(o), rightX, cy, (L.headerH * 0.6) / 65);
    rightX -= 320 * ((L.headerH * 0.6) / 65) * 0.6;           // 로고(아이콘+이름) 폭만큼 글자 영역을 줄인다
  }
  if (h.text) {
    ctx.save();
    ctx.font = `600 ${size}px ${SANS}`;
    ctx.fillStyle = fg(o);
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(ellipsize(ctx, h.text, Math.max(40, rightX - L.gridX)), L.gridX, cy);
    ctx.restore();
  }
}

/** 한 장을 그린다. 캔버스 크기를 정하고 배경 → 제목 줄 → 커버 격자 → 이름 블록 순서로 그려 Layout 을 돌려준다. */
export function renderTopster(canvas: HTMLCanvasElement, input: RenderInput): Layout | null {
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const { opts, cols, rows } = input;
  const showNames = !!namesOn(opts);
  const blocks = showNames ? nameBlocks(input.cells, cols, opts) : [];
  const font = fontFor(input.cell, cols, opts.font);
  const textW = showNames ? Math.max(measureList(ctx, blocks, font), font) : 0;
  const L = makeLayout({ cols, rows, cell: input.cell, gap: opts.gap, font: opts.font, header: !!input.header, textW });
  canvas.width = L.width;
  canvas.height = L.height;
  ctx.fillStyle = opts.bg === "black" ? "#000000" : "#ffffff";
  ctx.fillRect(0, 0, L.width, L.height);
  if (input.header) drawHeader(ctx, L, input.header, opts, input.drawLogo);
  drawCoverGrid(ctx, L, input.cells, input.images, opts);
  if (showNames) drawNameBlocks(ctx, L, blocks, opts);
  return L;
}

/** 이름 열 폭은 칸 크기에 비례한다 (글자 크기가 칸 크기에 비례). 저장 해상도를 줄일지 정할 때 한 번 재서 쓴다. */
export function textPerCell(ctx: Ctx, cells: NameCell[], cols: number, o: TopsterOptions, cell: number): number {
  if (!namesOn(o)) return 0;
  const font = fontFor(cell, cols, o.font);
  return Math.max(measureList(ctx, nameBlocks(cells, cols, o), font), font) / cell;
}

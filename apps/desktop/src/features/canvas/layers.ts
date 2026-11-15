import { BitmapLayer } from "@deck.gl/layers";
import { api, ImageMeta, MicroscopyLayer } from "../../api/client";
export function qiColor(label: string, selected: boolean): [number, number, number, number] {
  if (selected) return [255, 255, 255, 255];
  if (label === "Core") return [213, 94, 0, 235];
  if (label === "Margin") return [0, 158, 115, 235];
  return [86, 180, 233, 225];
}

export function percentile(sorted: number[], percent: number) {
  const index = Math.max(0, Math.min(sorted.length - 1, (percent / 100) * (sorted.length - 1)));
  const low = Math.floor(index);
  const high = Math.ceil(index);
  return sorted[low] + (sorted[high] - sorted[low]) * (index - low);
}

export function distance(left: [number, number], right: [number, number]) {
  return Math.hypot(left[0] - right[0], left[1] - right[1]);
}

export function pointInPolygon(point: [number, number], polygon: Array<[number, number]>) {
  let inside = false;
  for (let index = 0, previous = polygon.length - 1; index < polygon.length; previous = index++) {
    const [xi, yi] = polygon[index];
    const [xj, yj] = polygon[previous];
    const intersects = yi > point[1] !== yj > point[1]
      && point[0] < ((xj - xi) * (point[1] - yi)) / (yj - yi || Number.EPSILON) + xi;
    if (intersects) inside = !inside;
  }
  return inside;
}

export function rectangleAttributes(points: Array<[number, number]>) {
  const start = points[0];
  const end = points.at(-1)!;
  return {
    x: Math.min(start[0], end[0]),
    y: Math.min(start[1], end[1]),
    width: Math.abs(end[0] - start[0]),
    height: Math.abs(end[1] - start[1]),
  };
}

export function pxToUm([px, py]: [number, number], meta: ImageMeta, flipY = false): [number, number] {
  if (flipY) py = meta.full_height - py;
  const affine = meta.affine;
  return [
    affine[0][0] * px + affine[0][1] * py + affine[0][2],
    affine[1][0] * px + affine[1][1] * py + affine[1][2],
  ];
}

export function umToPx([x, y]: [number, number], meta: ImageMeta, flipY: boolean): [number, number] {
  const affine = meta.affine;
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  const px = (affine[1][1] * dx - affine[0][1] * dy) / determinant;
  let py = (-affine[1][0] * dx + affine[0][0] * dy) / determinant;
  if (flipY) py = meta.full_height - py;
  return [px, py];
}

export function cividis(value: number): [number, number, number, number] {
  const stops = [
    [0, 32, 76, 110],
    [0.25, 40, 72, 110],
    [0.5, 87, 93, 109],
    [0.75, 150, 127, 87],
    [1, 253, 233, 69],
  ];
  const clamped = Math.max(0, Math.min(1, value));
  const right = stops.findIndex((stop) => stop[0] >= clamped);
  if (right <= 0) return [stops[0][1], stops[0][2], stops[0][3], 225];
  const left = stops[right - 1];
  const next = stops[right];
  const amount = (clamped - left[0]) / (next[0] - left[0]);
  return [1, 2, 3].map((index) => Math.round(left[index] + (next[index] - left[index]) * amount)).concat(225) as [number, number, number, number];
}

export function cloneAffine(affine?: number[][] | null): number[][] {
  const source = affine?.length === 3 ? affine : [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  return source.map((row) => [...row]);
}

export function affinePoint(affine: number[][], [x, y]: [number, number]): [number, number] {
  return [
    affine[0][0] * x + affine[0][1] * y + affine[0][2],
    affine[1][0] * x + affine[1][1] * y + affine[1][2],
  ];
}

export function inverseAffinePoint(affine: number[][], [x, y]: [number, number]): [number, number] | null {
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  if (Math.abs(determinant) < 1e-12) return null;
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  return [
    (affine[1][1] * dx - affine[0][1] * dy) / determinant,
    (-affine[1][0] * dx + affine[0][0] * dy) / determinant,
  ];
}

export function imageSourceCorners(width: number, height: number): Array<[number, number]> {
  return [[0, 0], [width, 0], [width, height], [0, height]];
}

export function affineImageCorners(affine: number[][], width: number, height: number): Array<[number, number]> {
  return imageSourceCorners(width, height).map((point) => affinePoint(affine, point));
}

export function affineBounds(affine: number[][], width: number, height: number): ImageMeta["bounds_um"] {
  const corners = affineImageCorners(affine, width, height);
  const xs = corners.map((point) => point[0]);
  const ys = corners.map((point) => point[1]);
  return {
    min_x: Math.min(...xs),
    max_x: Math.max(...xs),
    min_y: Math.min(...ys),
    max_y: Math.max(...ys),
  };
}

export function bitmapImageCorners(
  affine: number[][],
  width: number,
  height: number,
  flipY: boolean,
): [[number, number], [number, number], [number, number], [number, number]] {
  const corners = affineImageCorners(affine, width, height);
  // DeckGL's four-corner BitmapLayer form is ordered by texture corners as
  // [left-bottom, left-top, right-top, right-bottom].  The affine corners
  // above are image-pixel [top-left, top-right, bottom-right, bottom-left].
  // Passing the affine order through directly rotates the texture by 90°.
  return flipY
    ? [corners[0], corners[3], corners[2], corners[1]]
    : [corners[3], corners[0], corners[1], corners[2]];
}

export function resizeAffineFromCorner(
  affine: number[][],
  width: number,
  height: number,
  cornerIndex: number,
  draggedWorld: [number, number],
  lockAspect: boolean,
): number[][] {
  const sourceCorners = imageSourceCorners(width, height);
  const corner = sourceCorners[cornerIndex];
  const opposite = sourceCorners[(cornerIndex + 2) % 4];
  const draggedLocal = inverseAffinePoint(affine, draggedWorld);
  if (!corner || !opposite || !draggedLocal) return cloneAffine(affine);
  let scaleX = (draggedLocal[0] - opposite[0]) / (corner[0] - opposite[0]);
  let scaleY = (draggedLocal[1] - opposite[1]) / (corner[1] - opposite[1]);
  const minimumScale = 0.02;
  scaleX = Math.max(minimumScale, scaleX);
  scaleY = Math.max(minimumScale, scaleY);
  if (lockAspect) {
    const uniform = Math.abs(scaleX - 1) >= Math.abs(scaleY - 1) ? scaleX : scaleY;
    scaleX = Math.max(minimumScale, uniform);
    scaleY = Math.max(minimumScale, uniform);
  }
  const anchorWorld = affinePoint(affine, opposite);
  const next = cloneAffine(affine);
  next[0][0] = affine[0][0] * scaleX;
  next[1][0] = affine[1][0] * scaleX;
  next[0][1] = affine[0][1] * scaleY;
  next[1][1] = affine[1][1] * scaleY;
  next[0][2] = anchorWorld[0] - next[0][0] * opposite[0] - next[0][1] * opposite[1];
  next[1][2] = anchorWorld[1] - next[1][0] * opposite[0] - next[1][1] * opposite[1];
  return next;
}

export function affineScaleRatios(affine: number[][], original: number[][]): [number, number] {
  const length = (matrix: number[][], column: number) => Math.hypot(matrix[0][column], matrix[1][column]);
  return [
    length(affine, 0) / Math.max(length(original, 0), 1e-12),
    length(affine, 1) / Math.max(length(original, 1), 1e-12),
  ];
}

export function pointInAffineImage([x, y]: [number, number], affine: number[][], width: number, height: number): boolean {
  const determinant = affine[0][0] * affine[1][1] - affine[0][1] * affine[1][0];
  if (Math.abs(determinant) < 1e-12) return false;
  const dx = x - affine[0][2];
  const dy = y - affine[1][2];
  const px = (affine[1][1] * dx - affine[0][1] * dy) / determinant;
  const py = (-affine[1][0] * dx + affine[0][0] * dy) / determinant;
  return px >= 0 && px <= width && py >= 0 && py <= height;
}

export function formatSigned(value: number): string {
  const normalized = Math.abs(value) < 0.005 ? 0 : value;
  return `${normalized >= 0 ? "+" : ""}${normalized.toFixed(2)}`;
}

export function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export function formatMetric(value: number | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(3) : "—";
}

export function mapMicroscopyPoint(layer: MicroscopyLayer, [px, py]: [number, number]): [number, number] {
  const tps = layer.display_transform?.thin_plate_spline;
  if (tps?.src?.length && tps.dst?.length === tps.src.length) {
    const params = tpsParameters(layer.id, tps.src, tps.dst, Number(tps.smoothing ?? 0));
    const values = [...tps.src.map((point) => { const radius = Math.hypot(px - point[0], py - point[1]); return radius > 0 ? radius * radius * Math.log(radius) : 0; }), 1, px, py];
    return [values.reduce((sum, value, index) => sum + value * params[index][0], 0), values.reduce((sum, value, index) => sum + value * params[index][1], 0)];
  }
  const affine = layer.display_transform?.affine ?? [[layer.pixel_size_x_um ?? 1, 0, 0], [0, layer.pixel_size_y_um ?? 1, 0], [0, 0, 1]];
  return [affine[0][0] * px + affine[0][1] * py + affine[0][2], affine[1][0] * px + affine[1][1] * py + affine[1][2]];
}

const TPS_CACHE = new Map<string, number[][]>();

export function tpsParameters(id: string, src: number[][], dst: number[][], smoothing: number): number[][] {
  const key = `${id}:${JSON.stringify(src)}:${JSON.stringify(dst)}:${smoothing}`;
  const cached = TPS_CACHE.get(key);
  if (cached) return cached;
  const n = src.length;
  const size = n + 3;
  const matrix = Array.from({ length: size }, () => Array(size).fill(0));
  const rhs = Array.from({ length: size }, () => [0, 0]);
  const kernel = (a: number[], b: number[]) => { const r = Math.hypot(a[0] - b[0], a[1] - b[1]); return r > 0 ? r * r * Math.log(r) : 0; };
  for (let row = 0; row < n; row++) {
    for (let col = 0; col < n; col++) matrix[row][col] = kernel(src[row], src[col]) + (row === col ? smoothing : 0);
    matrix[row][n] = 1; matrix[row][n + 1] = src[row][0]; matrix[row][n + 2] = src[row][1];
    matrix[n][row] = 1; matrix[n + 1][row] = src[row][0]; matrix[n + 2][row] = src[row][1];
    rhs[row] = [dst[row][0], dst[row][1]];
  }
  const augmented = matrix.map((row, index) => [...row, ...rhs[index]]);
  for (let col = 0; col < size; col++) {
    let pivot = col;
    for (let row = col + 1; row < size; row++) if (Math.abs(augmented[row][col]) > Math.abs(augmented[pivot][col])) pivot = row;
    if (Math.abs(augmented[pivot][col]) < 1e-12) continue;
    [augmented[col], augmented[pivot]] = [augmented[pivot], augmented[col]];
    const divisor = augmented[col][col];
    for (let j = col; j < size + 2; j++) augmented[col][j] /= divisor;
    for (let row = 0; row < size; row++) {
      if (row === col) continue;
      const factor = augmented[row][col];
      if (!factor) continue;
      for (let j = col; j < size + 2; j++) augmented[row][j] -= factor * augmented[col][j];
    }
  }
  const params = augmented.map((row) => [row[size], row[size + 1]]);
  TPS_CACHE.set(key, params);
  return params;
}

type WorldBounds = { minX: number; maxX: number; minY: number; maxY: number };

type VisibleMicroscopyTile = {
  x: number;
  y: number;
  mappedCorners: Array<[number, number]>;
};

export function microscopyTileGeometry(layer: MicroscopyLayer, level: number, x: number, y: number) {
  const count = 2 ** level;
  const left = x * layer.width / count;
  const right = (x + 1) * layer.width / count;
  const top = y * layer.height / count;
  const bottom = (y + 1) * layer.height / count;
  const centerX = (left + right) / 2;
  const centerY = (top + bottom) / 2;
  const sourceCorners: Array<[number, number]> = [
    [left, bottom],
    [left, top],
    [right, top],
    [right, bottom],
  ];
  // Mid-edge and centre samples keep the culling bounds conservative for TPS
  // registrations, whose edges need not remain straight in world space.
  const samples = [
    ...sourceCorners,
    [centerX, top],
    [right, centerY],
    [centerX, bottom],
    [left, centerY],
    [centerX, centerY],
  ] as Array<[number, number]>;
  const mappedSamples = samples.map((point) => mapMicroscopyPoint(layer, point));
  const xs = mappedSamples.map((point) => point[0]);
  const ys = mappedSamples.map((point) => point[1]);
  return {
    mappedCorners: mappedSamples.slice(0, 4),
    bounds: {
      minX: Math.min(...xs),
      maxX: Math.max(...xs),
      minY: Math.min(...ys),
      maxY: Math.max(...ys),
    },
  };
}

export function worldBoundsIntersect(left: WorldBounds, right: WorldBounds): boolean {
  return left.maxX >= right.minX && left.minX <= right.maxX
    && left.maxY >= right.minY && left.minY <= right.maxY;
}

/**
 * Walk only visible branches of the tile pyramid.
 *
 * Iterating every tile is cheap at overview levels, but a 78k-pixel SVS has
 * 262,144 addressable tiles at level 9.  A quadtree walk lets DeckGL use that
 * full-resolution level while still creating only the handful of tiles in the
 * current viewport.
 */
export function visibleMicroscopyTiles(layer: MicroscopyLayer, targetLevel: number, visible: WorldBounds): VisibleMicroscopyTile[] {
  const result: VisibleMicroscopyTile[] = [];
  const pending = [{ level: 0, x: 0, y: 0 }];
  while (pending.length) {
    const tile = pending.pop()!;
    const geometry = microscopyTileGeometry(layer, tile.level, tile.x, tile.y);
    if (!worldBoundsIntersect(geometry.bounds, visible)) continue;
    if (tile.level === targetLevel) {
      result.push({ x: tile.x, y: tile.y, mappedCorners: geometry.mappedCorners });
      continue;
    }
    const nextLevel = tile.level + 1;
    const nextX = tile.x * 2;
    const nextY = tile.y * 2;
    pending.push(
      { level: nextLevel, x: nextX, y: nextY },
      { level: nextLevel, x: nextX + 1, y: nextY },
      { level: nextLevel, x: nextX, y: nextY + 1 },
      { level: nextLevel, x: nextX + 1, y: nextY + 1 },
    );
  }
  return result;
}

export function microscopyBitmapLayers(layer: MicroscopyLayer, projectKey: string, channel: string, opacity: number, viewState: any, surfaceSize: { width: number; height: number }) {
  const origin = mapMicroscopyPoint(layer, [0, 0]);
  const unitX = mapMicroscopyPoint(layer, [1, 0]);
  const unitY = mapMicroscopyPoint(layer, [0, 1]);
  const sourceScale = Math.max(
    Math.hypot(unitX[0] - origin[0], unitX[1] - origin[1]),
    Math.hypot(unitY[0] - origin[0], unitY[1] - origin[1]),
    1e-9,
  );
  const screenScale = 2 ** Number(viewState?.zoom ?? 0);
  const screenSpan = Math.max(layer.width, layer.height) * sourceScale * screenScale;
  const tileSize = layer.tile_size || 256;
  // Use every pyramid level exposed by the server.  The old level-6 ceiling
  // forced a 78k-pixel SVS to remain ~5x downsampled at maximum zoom.
  const zoom = Math.min(
    Math.max(0, Number(layer.max_zoom) || 0),
    Math.max(0, Math.ceil(Math.log2(Math.max(screenSpan / tileSize, 1)))),
  );
  const target = viewState?.target ?? [0, 0];
  const visible = {
    minX: Number(target[0]) - surfaceSize.width / (2 * screenScale),
    maxX: Number(target[0]) + surfaceSize.width / (2 * screenScale),
    minY: Number(target[1]) - surfaceSize.height / (2 * screenScale),
    maxY: Number(target[1]) + surfaceSize.height / (2 * screenScale),
  };
  return visibleMicroscopyTiles(layer, zoom, visible).map((tile) => new BitmapLayer({
    id: `microscopy-${layer.id}-${zoom}-${tile.x}-${tile.y}`,
    image: api.microscopyTileUrl(projectKey, layer.id, zoom, tile.x, tile.y, channel),
    bounds: tile.mappedCorners as any,
    opacity,
    pickable: false,
  }));
}

export function formatNumber(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Missing";
  return Math.abs(value) >= 1000 || (value !== 0 && Math.abs(value) < 0.01) ? value.toExponential(2) : value.toFixed(2);
}

export function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function escapeHtml(value: string) {
  return value.replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[character]!);
}

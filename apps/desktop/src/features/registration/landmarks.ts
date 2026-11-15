export type LandmarkPoint = [number, number];

export function moveLandmark(point: LandmarkPoint, delta: LandmarkPoint, span: LandmarkPoint, size: LandmarkPoint): LandmarkPoint {
  if (![...point, ...delta, ...span, ...size].every(Number.isFinite) || size.some(value => value <= 0)) return point;
  return [point[0] + delta[0] * span[0] / size[0], point[1] + delta[1] * span[1] / size[1]];
}

export function restoreLandmarkPairs(source: unknown, target: unknown): Array<{ source: LandmarkPoint; target: LandmarkPoint }> {
  const valid = (value: unknown): value is LandmarkPoint[] => Array.isArray(value) && value.every(point =>
    Array.isArray(point) && point.length === 2 && point.every(value => typeof value === "number" && Number.isFinite(value)));
  if (!valid(source) || !valid(target) || source.length !== target.length) return [];
  return source.map((point, index) => ({ source: [...point], target: [...target[index]] }));
}

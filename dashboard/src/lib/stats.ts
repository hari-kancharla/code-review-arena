// Small statistics helpers shared by the figures.

/** A conditional rate as a whole percentage, or "not run" when the stage never ran. */
export const percent = (value: number | null | undefined) =>
  value == null ? "not run" : `${Math.round(value * 100)}%`;

/** 95% Wilson interval for k successes in n trials, the interval the engine uses. */
export function wilson(k: number, n: number): [number, number] | null {
  if (!n) return null;
  const z = 1.959964;
  const p = k / n;
  const denom = 1 + (z * z) / n;
  const centre = (p + (z * z) / (2 * n)) / denom;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / denom;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

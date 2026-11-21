// Small motion helpers shared by the client components.
//
// The site uses no animation library. Reveals are an IntersectionObserver flipping a
// class; the two canvases ease their own scroll and pointer values with `damp`, so
// movement trails the input slightly instead of snapping to it.

export const reducedMotion = () =>
  typeof window !== "undefined" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const clamp01 = (value: number) => (value < 0 ? 0 : value > 1 ? 1 : value);

/** Frame-rate independent exponential smoothing. tau is the time constant in ms. */
export const damp = (current: number, target: number, dtMs: number, tauMs: number) =>
  current + (target - current) * (1 - Math.exp(-dtMs / tauMs));

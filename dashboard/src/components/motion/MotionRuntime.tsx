"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

const REVEAL_SELECTOR = "[data-reveal]:not(.in), [data-stagger]:not(.in)";

/**
 * React tags every host element it has hydrated with an internal property. Parts of
 * a page inside a Suspense boundary hydrate later than the shell this runtime lives
 * in, and changing an element's class before React has claimed it makes React report
 * a hydration mismatch. So a reveal waits until its element carries the tag.
 *
 * This reads a React internal. If the property is ever renamed, `hydrated` returns
 * false and the fallback below reveals the element after a short wait instead.
 */
const hydrated = (el: Element) =>
  Object.keys(el).some((key) => key.startsWith("__reactFiber$") || key.startsWith("__reactProps$"));

const HYDRATION_WAIT_MS = 2500;

/**
 * Site-wide reveal runtime, mounted once in the shell. It adds `.in` to
 * `[data-reveal]` and `[data-stagger]` elements the first time they enter the
 * viewport; CSS in styles/motion.css does the rest. It re-scans after navigation
 * and whenever nodes are added, so late-mounting components need no wiring.
 */
export function MotionRuntime() {
  const pathname = usePathname();

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.motion = "on";
    root.dataset.motionReady = "";

    const waiting = new Map<HTMLElement, number>();
    let poll = 0;

    const show = (el: HTMLElement) => {
      const delay = el.dataset.delay;
      if (delay) el.style.setProperty("--reveal-delay", `${delay}ms`);
      el.classList.add("in");
    };

    const drain = () => {
      poll = 0;
      const now = performance.now();
      for (const [el, since] of waiting) {
        if (!el.isConnected) waiting.delete(el);
        else if (hydrated(el) || now - since > HYDRATION_WAIT_MS) {
          waiting.delete(el);
          show(el);
        }
      }
      if (waiting.size) poll = requestAnimationFrame(drain);
    };

    const reveal = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          const el = entry.target as HTMLElement;
          reveal.unobserve(el);
          if (hydrated(el)) show(el);
          else waiting.set(el, performance.now());
        }
        if (waiting.size && !poll) poll = requestAnimationFrame(drain);
      },
      { threshold: 0.1, rootMargin: "0px 0px -6% 0px" },
    );

    const scan = () => {
      for (const el of document.querySelectorAll(REVEAL_SELECTOR)) reveal.observe(el);
    };
    scan();

    let queued = 0;
    const mutation = new MutationObserver(() => {
      if (queued) return;
      queued = requestAnimationFrame(() => {
        queued = 0;
        scan();
      });
    });
    mutation.observe(document.body, { childList: true, subtree: true });

    // Printing shows the whole page at once, so nothing may still be waiting to scroll in.
    const showAll = () => {
      for (const el of document.querySelectorAll<HTMLElement>(REVEAL_SELECTOR)) el.classList.add("in");
    };
    window.addEventListener("beforeprint", showAll);

    return () => {
      window.removeEventListener("beforeprint", showAll);
      mutation.disconnect();
      if (queued) cancelAnimationFrame(queued);
      if (poll) cancelAnimationFrame(poll);
      reveal.disconnect();
      waiting.clear();
    };
  }, [pathname]);

  return null;
}

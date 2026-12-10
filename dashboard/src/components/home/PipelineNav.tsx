"use client";

import { useEffect, useState } from "react";

import s from "./Pipeline.module.css";

export type PipelineStage = { id: string; label: string; detail: string };

/**
 * The sticky stage list beside the evidence cards. It follows the card nearest the
 * middle of the viewport, and clicking a stage scrolls to its card.
 */
export function PipelineNav({ stages }: { stages: PipelineStage[] }) {
  const [active, setActive] = useState(stages[0]?.id ?? "");

  useEffect(() => {
    const cards = stages
      .map((stage) => document.getElementById(`stage-${stage.id}`))
      .filter((el): el is HTMLElement => Boolean(el));
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActive((entry.target as HTMLElement).dataset.stage ?? "");
        }
      },
      // A thin band across the middle of the viewport: whichever card crosses it is current.
      { rootMargin: "-46% 0px -46% 0px" },
    );
    cards.forEach((card) => io.observe(card));
    return () => io.disconnect();
  }, [stages]);

  const go = (id: string) => {
    const card = document.getElementById(`stage-${id}`);
    if (!card) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    card.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
  };

  return (
    <ol className={s.stages}>
      {stages.map((stage, index) => {
        const current = stage.id === active;
        return (
          <li data-current={current ? "" : undefined} key={stage.id}>
            <button aria-current={current ? "step" : undefined} onClick={() => go(stage.id)} type="button">
              <span className={s.stageIndex}>{String(index + 1).padStart(2, "0")}</span>
              <span className={s.stageLabel}>{stage.label}</span>
            </button>
            <div className={s.stageDetail}>
              <p>{stage.detail}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

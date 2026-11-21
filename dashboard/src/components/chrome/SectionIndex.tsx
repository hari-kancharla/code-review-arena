"use client";

import { useEffect, useState } from "react";

import s from "./SectionIndex.module.css";

export type IndexItem = { id: string; label: string };

/**
 * A sticky list of the sections on a long page. It marks the section being read and
 * jumps to any other on click. The links are real anchors, so it works without
 * JavaScript and the address bar always points at the section.
 */
export function SectionIndex({ items, label = "On this page" }: { items: IndexItem[]; label?: string }) {
  const [active, setActive] = useState(items[0]?.id ?? "");

  useEffect(() => {
    const targets = items
      .map((item) => document.getElementById(item.id))
      .filter((el): el is HTMLElement => Boolean(el));
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) if (entry.isIntersecting) setActive(entry.target.id);
      },
      // A band across the upper part of the viewport: the section crossing it is current.
      { rootMargin: "-22% 0px -68% 0px" },
    );
    targets.forEach((target) => io.observe(target));
    return () => io.disconnect();
  }, [items]);

  return (
    <nav aria-label={label} className={s.root}>
      <p className={s.label}>{label}</p>
      <ol>
        {items.map((item, index) => (
          <li data-current={item.id === active ? "" : undefined} key={item.id}>
            <a aria-current={item.id === active ? "location" : undefined} href={`#${item.id}`}>
              <span>{String(index + 1).padStart(2, "0")}</span>
              {item.label}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

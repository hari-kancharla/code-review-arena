"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { DOCS_GROUPS, DOCS_PAGES } from "../lib/docsNav";

/**
 * Frame for every documentation page: the map of the docs on the left, the article
 * on the right, and previous/next links underneath so the docs read in order.
 */
export function DocsLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/docs";
  // On a phone the page list sits behind one button, so the article starts on the first screen.
  const [listOpen, setListOpen] = useState(false);
  useEffect(() => setListOpen(false), [pathname]);
  const at = DOCS_PAGES.findIndex((page) => page.href === pathname);
  const previous = at > 0 ? DOCS_PAGES[at - 1] : null;
  const next = at >= 0 && at < DOCS_PAGES.length - 1 ? DOCS_PAGES[at + 1] : at === -1 ? DOCS_PAGES[0] : null;

  return (
    <div className="docs-layout">
      <aside className="docs-nav" data-index={pathname === "/docs" ? "" : undefined} data-open={listOpen ? "" : undefined}>
        <button
          aria-controls="docs-nav-list"
          aria-expanded={listOpen}
          className="docs-nav-toggle"
          onClick={() => setListOpen((state) => !state)}
          type="button"
        >
          All documentation
          <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
            <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </svg>
        </button>
        <nav aria-label="Documentation" id="docs-nav-list">
          <Link aria-current={pathname === "/docs" ? "page" : undefined} className="docs-home" href="/docs">
            All documentation
          </Link>
          {DOCS_GROUPS.map((group) => (
            <div className="docs-group" key={group.title}>
              <p>{group.title}</p>
              <ul>
                {group.pages.map((page) => (
                  <li key={page.href}>
                    <Link aria-current={pathname === page.href ? "page" : undefined} href={page.href}>
                      {page.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
      </aside>

      <div className="docs-main">
        <article className="prose">{children}</article>
        {previous || next ? (
          <nav aria-label="More documentation" className="docs-pager">
            {previous ? (
              <Link className="docs-pager-link" href={previous.href}>
                <span>Previous</span>
                <strong>{previous.title}</strong>
              </Link>
            ) : (
              <span />
            )}
            {next ? (
              <Link className="docs-pager-link docs-pager-next" href={next.href}>
                <span>{at === -1 ? "Start here" : "Next"}</span>
                <strong>{next.title}</strong>
              </Link>
            ) : null}
          </nav>
        ) : null}
      </div>
    </div>
  );
}

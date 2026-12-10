"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Logo } from "../brand/Logo";
import { GITHUB_URL, NAV_GROUPS, NAV_LINKS, isActive } from "./nav";
import s from "./SiteNav.module.css";

type Theme = "light" | "dark";

/**
 * Floating navigation bar.
 *
 * - Re-themes itself to match whichever band sits underneath it (`data-nav-theme`).
 * - "Evaluate" and "Evidence" open a shared panel on hover, click or keyboard.
 * - Below 1024px the links move into a full-height drawer with a scroll lock.
 */
export function SiteNav() {
  const pathname = usePathname() ?? "/";
  // The home page opens on a dark hero; start there so the bar never flashes light.
  const [theme, setTheme] = useState<Theme>(pathname === "/" ? "dark" : "light");
  const [menu, setMenu] = useState<string | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const rootRef = useRef<HTMLElement>(null);
  const timer = useRef<number>(0);
  // Whether the open menu was opened by hovering. A click then confirms it instead of closing it.
  const byHover = useRef(false);
  const lastGroup = useRef(NAV_GROUPS[0].id);
  if (menu) lastGroup.current = menu;

  // Match the band under the bar.
  useEffect(() => {
    let raf = 0;
    const read = () => {
      raf = 0;
      const root = rootRef.current;
      if (!root) return;
      const rect = root.getBoundingClientRect();
      const y = rect.top + Math.min(rect.height, 64) / 2;
      let next: Theme = "light";
      // Rect test rather than hit-testing: it also works while the page is in a
      // background tab, where elementsFromPoint returns nothing.
      for (const band of document.querySelectorAll<HTMLElement>("[data-nav-theme]")) {
        if (root.contains(band)) continue;
        const box = band.getBoundingClientRect();
        if (box.top <= y && box.bottom > y) next = (band.dataset.navTheme as Theme) || "light";
      }
      setTheme(next);
      setScrolled(window.scrollY > 12);
    };
    const queue = () => {
      if (!raf) raf = requestAnimationFrame(read);
    };
    read();
    // Bands can mount after the first paint; look again once they have.
    const settle = window.setTimeout(read, 250);
    window.addEventListener("scroll", queue, { passive: true });
    window.addEventListener("resize", queue, { passive: true });
    document.addEventListener("visibilitychange", queue);
    return () => {
      window.clearTimeout(settle);
      if (raf) cancelAnimationFrame(raf);
      window.removeEventListener("scroll", queue);
      window.removeEventListener("resize", queue);
      document.removeEventListener("visibilitychange", queue);
    };
  }, [pathname]);

  // Navigation closes everything.
  useEffect(() => {
    setMenu(null);
    setDrawer(false);
  }, [pathname]);

  // Drawer: lock scroll, take the rest of the page out of reach, move focus in.
  useEffect(() => {
    if (!drawer) return;
    const root = document.documentElement;
    const previous = root.style.overflow;
    root.style.overflow = "hidden";
    const behind = [...document.body.children].filter(
      (el): el is HTMLElement => el instanceof HTMLElement && el !== rootRef.current && el.tagName !== "SCRIPT",
    );
    behind.forEach((el) => el.setAttribute("inert", ""));
    rootRef.current?.querySelector<HTMLElement>("#nav-drawer a")?.focus({ preventScroll: true });
    return () => {
      root.style.overflow = previous;
      behind.forEach((el) => el.removeAttribute("inert"));
    };
  }, [drawer]);

  useEffect(() => {
    if (!menu && !drawer) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (menu) {
        const trigger = rootRef.current?.querySelector<HTMLElement>(`[data-trigger="${menu}"]`);
        setMenu(null);
        trigger?.focus();
      } else {
        setDrawer(false);
        rootRef.current?.querySelector<HTMLElement>("[data-drawer-toggle]")?.focus();
      }
    };
    const onPointer = (event: PointerEvent) => {
      if (menu && !rootRef.current?.contains(event.target as Node)) setMenu(null);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onPointer);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onPointer);
    };
  }, [menu, drawer]);

  // A wide viewport never shows the drawer.
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1024px)");
    const onChange = () => query.matches && setDrawer(false);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  const openSoon = useCallback((id: string) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      byHover.current = true;
      setMenu(id);
    }, 120);
  }, []);
  const closeSoon = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setMenu(null), 250);
  }, []);
  const hold = useCallback(() => window.clearTimeout(timer.current), []);

  const shown = NAV_GROUPS.find((group) => group.id === lastGroup.current) ?? NAV_GROUPS[0];

  // The panel is one shared element placed after the whole link row, so keyboard
  // order is kept by hand: Tab on an open trigger enters its panel, Shift+Tab on the
  // first item returns to the trigger, Tab on the last item moves on along the row.
  const focusPanel = () =>
    window.requestAnimationFrame(() => document.querySelector<HTMLElement>("#nav-panel a")?.focus());
  const onTriggerKey = (event: React.KeyboardEvent<HTMLButtonElement>, id: string, open: boolean) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      hold();
      byHover.current = false;
      setMenu(id);
      focusPanel();
    } else if (event.key === "Tab" && !event.shiftKey && open) {
      event.preventDefault();
      focusPanel();
    }
  };
  const onPanelKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Tab" || !menu) return;
    const items = [...event.currentTarget.querySelectorAll<HTMLElement>("a")];
    const trigger = document.querySelector<HTMLElement>(`[data-trigger="${menu}"]`);
    if (event.shiftKey && document.activeElement === items[0]) {
      event.preventDefault();
      trigger?.focus();
    } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
      event.preventDefault();
      setMenu(null);
      ((trigger?.nextElementSibling as HTMLElement | null) ?? trigger)?.focus();
    }
  };

  return (
    <header
      className={s.root}
      data-drawer={drawer ? "open" : "closed"}
      data-inner={pathname === "/" ? undefined : ""}
      data-menu={menu ? "open" : "closed"}
      data-scrolled={scrolled ? "" : undefined}
      data-theme={drawer ? "light" : theme}
      onBlur={(event) => {
        // Focus moved to something outside the header: the open menu goes with it.
        const next = event.relatedTarget as Node | null;
        if (menu && next && !event.currentTarget.contains(next)) setMenu(null);
      }}
      ref={rootRef}
    >
      <div className={s.bar} onPointerLeave={(e) => e.pointerType === "mouse" && closeSoon()}>
        <Link aria-label="Code Review Arena home" className={s.brand} href="/">
          <Logo />
        </Link>

        <nav aria-label="Primary" className={s.links}>
          {NAV_GROUPS.map((group) => {
            const current = group.items.some((item) => isActive(pathname, item.href));
            const open = menu === group.id;
            return (
              <button
                aria-controls="nav-panel"
                aria-expanded={open}
                className={s.link}
                data-current={current ? "" : undefined}
                data-trigger={group.id}
                key={group.id}
                onClick={() => {
                  hold();
                  if (open && byHover.current) byHover.current = false;
                  else setMenu(open ? null : group.id);
                }}
                onKeyDown={(event) => onTriggerKey(event, group.id, open)}
                onPointerEnter={(e) => e.pointerType === "mouse" && openSoon(group.id)}
                type="button"
              >
                {group.label}
                <svg aria-hidden="true" className={s.caret} height="10" viewBox="0 0 10 10" width="10">
                  <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
                </svg>
              </button>
            );
          })}
          {NAV_LINKS.map((item) => (
            <Link
              aria-current={isActive(pathname, item.href) ? "page" : undefined}
              className={s.link}
              data-current={isActive(pathname, item.href) ? "" : undefined}
              href={item.href}
              key={item.href}
              onPointerEnter={(e) => e.pointerType === "mouse" && closeSoon()}
            >
              {item.label}
            </Link>
          ))}
        </nav>

        <div
          aria-hidden={!menu}
          className={s.panel}
          id="nav-panel"
          onKeyDown={onPanelKey}
          onPointerEnter={hold}
          // The panel stays mounted so it can animate out; keep it out of the tab order.
          {...(!menu ? { inert: true } : {})}
        >
          <div className={s.panelInner} key={shown.id}>
            <div className={s.panelIntro}>
              <p className="ui-label">{shown.label}</p>
              <p className={s.panelBlurb}>{shown.blurb}</p>
            </div>
            <ul className={s.panelList}>
              {shown.items.map((item) => (
                <li key={item.href}>
                  <Link
                    aria-current={isActive(pathname, item.href) ? "page" : undefined}
                    className={s.panelItem}
                    href={item.href}
                    onClick={() => setMenu(null)}
                  >
                    <span className={s.panelTitle}>
                      {item.label}
                      <span aria-hidden="true" className={s.panelArrow}>
                        →
                      </span>
                    </span>
                    <span className={s.panelText}>{item.description}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
        <div className={s.actions}>
          <a className={s.github} href={GITHUB_URL} rel="noreferrer" target="_blank">
            GitHub
            <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
              <path d="M2.5 7.5 7.5 2.5M3.5 2.5h4v4" fill="none" stroke="currentColor" strokeWidth="1.3" />
            </svg>
          </a>
          <Link className={`ui-btn ui-btn--sm ${s.cta}`} href="/gate">
            Run a repair gate
          </Link>
          <button
            aria-controls="nav-drawer"
            aria-expanded={drawer}
            aria-label={drawer ? "Close menu" : "Open menu"}
            className={s.toggle}
            data-drawer-toggle=""
            onClick={() => setDrawer((value) => !value)}
            type="button"
          >
            <span aria-hidden="true" className={s.bars}>
              <i />
              <i />
            </span>
          </button>
        </div>

      </div>

      <div aria-label="Menu" aria-modal="true" className={s.drawer} id="nav-drawer" role="dialog" {...(!drawer ? { inert: true } : {})}>
        <div className={s.drawerScroll}>
          {NAV_GROUPS.map((group) => (
            <section className={s.drawerGroup} key={group.id}>
              <p className="ui-label">{group.label}</p>
              <ul>
                {group.items.map((item) => (
                  <li key={item.href}>
                    <Link
                      aria-current={isActive(pathname, item.href) ? "page" : undefined}
                      className={s.drawerLink}
                      href={item.href}
                      onClick={() => setDrawer(false)}
                    >
                      <span>{item.label}</span>
                      <small>{item.description}</small>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <section className={s.drawerGroup}>
            <p className="ui-label">Docs</p>
            <ul>
              {NAV_LINKS.map((item) => (
                <li key={item.href}>
                  <Link
                    aria-current={isActive(pathname, item.href) ? "page" : undefined}
                    className={s.drawerLink}
                    href={item.href}
                    onClick={() => setDrawer(false)}
                  >
                    <span>{item.label}</span>
                    <small>{item.description}</small>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
          <div className={s.drawerActions}>
            <Link className="ui-btn" href="/gate" onClick={() => setDrawer(false)}>
              Run a repair gate <span className="ui-arrow">→</span>
            </Link>
            <a className="ui-btn ui-btn--ghost" href={GITHUB_URL} rel="noreferrer" target="_blank">
              GitHub
            </a>
          </div>
        </div>
      </div>
    </header>
  );
}

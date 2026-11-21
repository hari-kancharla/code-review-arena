import Link from "next/link";

import { LogoMark } from "../brand/Logo";
import { FooterWordmark } from "./FooterWordmark";
import { StatusPill } from "./StatusPill";
import { GITHUB_URL, NAV_GROUPS } from "./nav";
import s from "./SiteFooter.module.css";

const READ = [
  { href: "/methodology", label: "Methodology" },
  { href: "/docs", label: "Docs" },
  { href: "/docs/getting-started", label: "Getting started" },
  { href: "/docs/metrics", label: "Metrics" },
  { href: "/docs/adding-reviewers", label: "Adding reviewers" },
];

const PROJECT = [
  { href: GITHUB_URL, label: "GitHub" },
  { href: `${GITHUB_URL}/blob/main/CHANGELOG.md`, label: "Changelog" },
  { href: `${GITHUB_URL}/blob/main/SECURITY.md`, label: "Security" },
  { href: `${GITHUB_URL}/blob/main/CONTRIBUTING.md`, label: "Contributing" },
  { href: `${GITHUB_URL}/blob/main/LICENSE`, label: "MIT license" },
];

export function SiteFooter() {
  return (
    <footer className={s.root} data-nav-theme="dark" data-theme="dark">
      <div className={s.stage}>
        <div className={s.stageMeta}>
          <span className="ui-label">Code Review</span>
          <span className="ui-label">Repair passed · Repair failed · Not measured</span>
        </div>
        <div className={s.wordmark}>
          <FooterWordmark className={s.canvas} />
          <span aria-hidden="true" className={s.fallback}>
            ARENA
          </span>
        </div>
      </div>

      <div className={`ui-container ${s.body}`}>
        <div className={s.lead}>
          <Link aria-label="Code Review Arena home" className={s.mark} href="/">
            <LogoMark size={34} />
          </Link>
          <p className={s.statement}>
            An open-source local benchmark. It applies an AI code reviewer’s patch to a pull request
            with a seeded bug, runs the tests and reports whether the repair passed.
          </p>
          <StatusPill />
        </div>

        <nav aria-label="Footer" className={s.columns}>
          {NAV_GROUPS.map((group) => (
            <div key={group.id}>
              <h2 className="ui-label">{group.label}</h2>
              <ul>
                {group.items.map((item) => (
                  <li key={item.href}>
                    <Link href={item.href}>{item.label}</Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <div>
            <h2 className="ui-label">Docs</h2>
            <ul>
              {READ.map((item) => (
                <li key={item.href}>
                  <Link href={item.href}>{item.label}</Link>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="ui-label">Project</h2>
            <ul>
              {PROJECT.map((item) => (
                <li key={item.href}>
                  <a href={item.href} rel="noreferrer" target="_blank">
                    {item.label}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        </nav>
      </div>

      <div className={`ui-container ${s.base}`}>
        <p>Code Review Arena. Open source under the MIT license.</p>
        <p>Controls are deterministic scripts built into the benchmark, not models or products.</p>
        <a className="ui-link" href="#main-content">
          Back to top <span aria-hidden="true">↑</span>
        </a>
      </div>
    </footer>
  );
}

// Single source for site navigation: the header, the mobile drawer and the footer
// all read from here so a route is only ever named once.

export const GITHUB_URL = "https://github.com/hari-kancharla/code-review-arena";

export type NavItem = {
  href: string;
  label: string;
  description: string;
};

export type NavGroup = {
  id: string;
  label: string;
  blurb: string;
  items: NavItem[];
};

export const NAV_GROUPS: NavGroup[] = [
  {
    id: "evaluate",
    label: "Evaluate",
    blurb: "Run one reviewer on one pinned case and see whether its patch passes.",
    items: [
      {
        href: "/gate",
        label: "Repair gate",
        description: "Run one reviewer on one case from the browser.",
      },
      {
        href: "/experiments",
        label: "Experiments",
        description: "Repeated trials under one frozen measurement protocol.",
      },
      {
        href: "/compare",
        label: "Compare",
        description: "Two runs aligned case by case, with the stages that differ marked.",
      },
      {
        href: "/verify",
        label: "Verify",
        description: "Reproducible checks and control outcomes for this checkout.",
      },
    ],
  },
  {
    id: "evidence",
    label: "Results",
    blurb: "Ranked runs, per-case traces, audit reports and the cases.",
    items: [
      {
        href: "/leaderboard",
        label: "Leaderboard",
        description: "Your local runs, ranked by validated_case_rate.",
      },
      {
        href: "/runs",
        label: "Runs",
        description: "Every saved run, with detection, validation and trust status.",
      },
      {
        href: "/reports/audit-v1",
        label: "Reports",
        description: "Audit reports for the audit_v1 and audit_v2 packs.",
      },
      {
        href: "/cases",
        label: "Cases",
        description: "The seeded pull requests, their tests and validators.",
      },
    ],
  },
];

export const NAV_LINKS: NavItem[] = [
  {
    href: "/methodology",
    label: "Methodology",
    description: "How a case is scored, stage by stage.",
  },
  {
    href: "/docs",
    label: "Docs",
    description: "Run, inspect and interpret Code Review Arena locally.",
  },
];

export function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  // Reports has two pages under one nav entry.
  if (href.startsWith("/reports")) return pathname.startsWith("/reports");
  return pathname === href || pathname.startsWith(`${href}/`);
}

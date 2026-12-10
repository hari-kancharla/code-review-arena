// The documentation map: one place that names every docs page, in reading order.
// The sidebar, the docs home page and the previous/next links all read from it.

export type DocsPage = { href: string; title: string; summary: string };
export type DocsGroup = { title: string; pages: DocsPage[] };

export const DOCS_GROUPS: DocsGroup[] = [
  {
    title: "Start",
    pages: [
      {
        href: "/docs/getting-started",
        title: "Getting started",
        summary: "Install, validate a pack, run one repair gate and start the API.",
      },
      {
        href: "/docs/cli-reference",
        title: "CLI reference",
        summary: "Commands for validation, execution, ranking, reports and serving.",
      },
      {
        href: "/docs/troubleshooting",
        title: "Troubleshooting",
        summary: "Fixes for common install, report, API and dashboard problems.",
      },
    ],
  },
  {
    title: "How scoring works",
    pages: [
      {
        href: "/docs/metrics",
        title: "Metrics",
        summary: "What detection_f_beta and validated_case_rate each measure.",
      },
      {
        href: "/docs/patch-validation",
        title: "Patch validation",
        summary: "What Arena does with a reviewer's patch, step by step.",
      },
      {
        href: "/docs/validators",
        title: "Structural validators",
        summary: "The repair-property checks that run beside the tests.",
      },
      {
        href: "/docs/reference-patches",
        title: "Reference patches",
        summary: "The known-good fixes used to check the pipeline itself.",
      },
    ],
  },
  {
    title: "Benchmark packs",
    pages: [
      {
        href: "/docs/audit-pack-v1",
        title: "Audit pack v1",
        summary: "Ten patch-backed cases: security, distributed systems, RAG, concurrency.",
      },
      {
        href: "/docs/audit-pack-v2",
        title: "Audit pack v2",
        summary: "A second batch of certified cases targeting logic defects.",
      },
      {
        href: "/docs/adding-cases",
        title: "Adding cases",
        summary: "Extend a pack with a reproducible seeded defect.",
      },
    ],
  },
  {
    title: "Reviewers",
    pages: [
      {
        href: "/docs/adding-reviewers",
        title: "Adding reviewers",
        summary: "Connect a reviewer and keep its output parseable.",
      },
      {
        href: "/docs/custom-command-reviewer",
        title: "Custom command reviewer",
        summary: "Run an external agent as a subprocess that prints JSON.",
      },
    ],
  },
  {
    title: "Reports and CI",
    pages: [
      {
        href: "/docs/audit-report",
        title: "Audit report",
        summary: "Turn saved runs into Markdown and dashboard JSON.",
      },
      {
        href: "/docs/github-action",
        title: "GitHub Action",
        summary: "Run Arena in CI and keep the runs as an artifact.",
      },
    ],
  },
];

export const DOCS_PAGES: DocsPage[] = DOCS_GROUPS.flatMap((group) => group.pages);

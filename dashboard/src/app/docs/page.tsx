import Link from "next/link";

import { DocsLayout } from "../../components/DocsLayout";
import { PageHeader } from "../../components/PageHeader";
import { DOCS_GROUPS } from "../../lib/docsNav";


export const metadata = { title: "Docs" };
export default function DocsPage() {
  return (
    <>
      <PageHeader eyebrow="Documentation" title="Documentation" description="Run, inspect, and interpret Code Review Arena locally." />
      <DocsLayout>
        <div className="docs-index">
          {DOCS_GROUPS.map((group) => (
            <section aria-label={group.title} className="docs-index-group" key={group.title}>
              <h2>{group.title}</h2>
              <ul>
                {group.pages.map((page) => (
                  <li key={page.href}>
                    <Link href={page.href}>
                      <strong>{page.title}</strong>
                      <span>{page.summary}</span>
                      <i aria-hidden="true">→</i>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </DocsLayout>
    </>
  );
}

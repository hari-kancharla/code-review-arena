import Link from "next/link";

import { PageHeader } from "../components/PageHeader";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <>
      <PageHeader
        description="Nothing is recorded at this address. A run or case id may be mistyped, or the run may belong to a different checkout."
        eyebrow="404"
        title="Page not found"
      />
      <ul className="not-found-links">
        <li>
          <Link href="/runs">All runs</Link>
        </li>
        <li>
          <Link href="/cases">All cases</Link>
        </li>
        <li>
          <Link href="/docs">Documentation</Link>
        </li>
        <li>
          <Link href="/">Home</Link>
        </li>
      </ul>
    </>
  );
}

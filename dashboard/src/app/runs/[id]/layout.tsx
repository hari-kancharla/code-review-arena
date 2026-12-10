import type { ReactNode } from "react";

import { safeDecode } from "../../../lib/dates";
export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // A template here keeps the site name on the pages below this one.
  return { title: { default: `Run ${safeDecode(id)}`, template: "%s · Code Review Arena" } };
}

export default function RunLayout({ children }: { children: ReactNode }) {
  return children;
}

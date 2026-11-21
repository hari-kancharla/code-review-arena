import type { ReactNode } from "react";

// The gate page is a client component, so its title is set here.
export const metadata = { title: "Repair gate" };

export default function GateLayout({ children }: { children: ReactNode }) {
  return children;
}

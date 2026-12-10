"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

/**
 * The page frame. The home page is full-bleed and lays out its own bands; every
 * other route sits in the padded application shell below the floating nav.
 */
export function MainFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const bare = pathname === "/";
  return (
    <main className={bare ? "frame-bare" : "shell"} id="main-content" tabIndex={-1}>
      {children}
    </main>
  );
}

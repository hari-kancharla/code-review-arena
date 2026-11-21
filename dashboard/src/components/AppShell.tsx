import type { ReactNode } from "react";

import { MainFrame } from "./chrome/MainFrame";
import { SiteFooter } from "./chrome/SiteFooter";
import { SiteNav } from "./chrome/SiteNav";
import { MotionRuntime } from "./motion/MotionRuntime";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>
      <SiteNav />
      <MainFrame>{children}</MainFrame>
      <SiteFooter />
      <MotionRuntime />
    </>
  );
}

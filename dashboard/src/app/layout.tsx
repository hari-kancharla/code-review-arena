import "../styles/legacy.css";
import "../styles/tokens.css";
import "../styles/base.css";
import "../styles/app.css";
import "../styles/motion.css";

import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AppShell } from "../components/AppShell";
import { MOTION_BOOT_SCRIPT } from "../lib/motionBoot";

export const metadata: Metadata = {
  title: {
    default: "Code Review Arena",
    template: "%s · Code Review Arena",
  },
  description:
    "Open-source local benchmark that applies an AI code reviewer's patch to a pull request with a seeded bug, runs the tests and reports whether the repair passed.",
};

export const viewport: Viewport = {
  themeColor: "#0b0a0f",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      className={`${GeistSans.variable} ${GeistMono.variable}`}
      lang="en"
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: MOTION_BOOT_SCRIPT }} />
      </head>
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}

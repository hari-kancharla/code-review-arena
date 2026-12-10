"use client";

import { useEffect, useState } from "react";

import s from "./SiteFooter.module.css";

type Status = { api: "checking" | "up" | "down"; version?: string | null };

/** Live readout of the Arena API this dashboard is pointed at. */
export function StatusPill() {
  const [status, setStatus] = useState<Status>({ api: "checking" });

  useEffect(() => {
    let alive = true;
    const check = () =>
      fetch("/api/status", { cache: "no-store" })
        .then((response) => response.json() as Promise<Status>)
        .then((next) => alive && setStatus(next))
        .catch(() => alive && setStatus({ api: "down" }));
    check();
    const timer = window.setInterval(check, 30_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  const label =
    status.api === "up"
      ? `Arena API ${status.version ? `v${status.version} ` : ""}connected`
      : status.api === "down"
        ? "Arena API offline · showing shipped audit results"
        : "Checking Arena API";

  return (
    <p aria-live="polite" className={s.status} data-state={status.api}>
      <i aria-hidden="true" />
      {label}
    </p>
  );
}

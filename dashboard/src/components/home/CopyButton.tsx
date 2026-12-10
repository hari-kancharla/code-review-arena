"use client";

import { useState } from "react";

/** Copies a command to the clipboard and confirms it in place. */
export function CopyButton({ value, className, label = "Copy" }: { value: string; className?: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button aria-label={`${label}: ${value}`} className={className} data-copied={copied ? "" : undefined} onClick={copy} type="button">
      {copied ? "Copied" : label}
    </button>
  );
}

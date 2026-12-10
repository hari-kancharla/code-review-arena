"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useCallback } from "react";

/**
 * Filter state kept in the query string, so a filtered view can be linked to and
 * survives a reload. Values are written with history.replaceState: the page does
 * not go back to the server, and the back button is not filled with filter steps.
 *
 * A value equal to its default is left out of the URL.
 */
export function useUrlState<K extends string>(defaults: Record<K, string>) {
  const params = useSearchParams();
  const pathname = usePathname();

  const get = (key: K) => params.get(key) ?? defaults[key];

  const set = useCallback(
    (key: K, value: string) => {
      const next = new URLSearchParams(window.location.search);
      if (value === defaults[key]) next.delete(key);
      else next.set(key, value);
      const query = next.toString();
      window.history.replaceState(null, "", query ? `${pathname}?${query}` : pathname);
    },
    // The defaults object is rebuilt on every render; its values are what matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pathname, JSON.stringify(defaults)],
  );

  /** How many keys currently differ from their default. */
  const active = (Object.keys(defaults) as K[]).filter((key) => get(key) !== defaults[key]).length;

  return { get, set, active };
}

// Timestamps are printed from their own text instead of through Date, so the server
// and the browser always print the same thing, whatever their time zones and locales.

const PATTERN = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/;

/** "2026-11-21T00:58:33" as "2026-11-21 00:58". Anything else is returned as it came. */
export function stamp(iso: string | null | undefined) {
  const match = iso?.match(PATTERN);
  return match ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}` : (iso ?? "");
}

/** The same without the year, for dense rows: "11-21 00:58". */
export function shortStamp(iso: string | null | undefined) {
  const match = iso?.match(PATTERN);
  return match ? `${match[2]}-${match[3]} ${match[4]}:${match[5]}` : (iso ?? "");
}

/** decodeURIComponent that returns the raw text when the address is malformed. */
export function safeDecode(value: string) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

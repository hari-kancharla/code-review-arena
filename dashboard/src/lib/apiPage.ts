import { notFound } from "next/navigation";

import { fetchJson } from "./api";

/**
 * fetchJson for a page whose address names one record. When the API answers 404,
 * the reader gets the not-found page instead of the error page: the address is
 * wrong, nothing failed.
 */
export async function fetchRecord<T>(path: string): Promise<T> {
  try {
    return await fetchJson<T>(path);
  } catch (error) {
    if (error instanceof Error && error.message.endsWith(": 404")) notFound();
    throw error;
  }
}

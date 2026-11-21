// Reports whether the Arena API behind this dashboard is reachable. The footer shows
// the result, so a reader can tell live results from the shipped snapshot at a glance.

export const dynamic = "force-dynamic";

const apiBase = () =>
  (process.env.ARENA_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(
    /\/$/,
    "",
  );

export async function GET() {
  const headers = { "cache-control": "no-store" };
  try {
    const response = await fetch(`${apiBase()}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(1500),
    });
    if (!response.ok) return Response.json({ api: "down" }, { headers });
    const body = (await response.json()) as { version?: unknown };
    return Response.json(
      { api: "up", version: typeof body.version === "string" ? body.version : null },
      { headers },
    );
  } catch {
    return Response.json({ api: "down" }, { headers });
  }
}

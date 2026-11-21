const apiBase = () =>
  (process.env.ARENA_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(
    /\/$/,
    "",
  );

type RouteContext = { params: Promise<{ path: string[] }> };
const MAX_PROXY_BODY_BYTES = 1_048_576;

class ProxyBodyTooLarge extends Error {}

async function readBoundedBody(request: Request): Promise<ArrayBuffer> {
  const contentLength = request.headers.get("content-length");
  if (contentLength && Number(contentLength) > MAX_PROXY_BODY_BYTES) {
    throw new ProxyBodyTooLarge();
  }
  if (!request.body) return new ArrayBuffer(0);
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > MAX_PROXY_BODY_BYTES) {
      await reader.cancel();
      throw new ProxyBodyTooLarge();
    }
    chunks.push(value);
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body.buffer;
}

function allowed(path: string[], method: string) {
  if (method === "GET") {
    return (
      (path.length === 2 && path[0] === "runs") ||
      (path.length === 3 && path[0] === "runs" && path[1] === "jobs") ||
      (path.length === 1 && path[0] === "cases") ||
      (path.length === 1 && path[0] === "experiments") ||
      (path.length === 2 && path[0] === "experiments")
    );
  }
  return (
    method === "POST" &&
    ((path.length === 1 && path[0] === "experiments") ||
      (path.length === 1 && path[0] === "runs") ||
      (path.length === 3 &&
        path[0] === "experiments" &&
        ["variants", "runs", "baseline"].includes(path[2])))
  );
}

async function proxy(
  request: Request,
  context: RouteContext,
  token: string | undefined,
) {
  const { path } = await context.params;
  if (!allowed(path, request.method)) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }
  const target = `${apiBase()}/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;
  const writeToken = process.env.ARENA_API_WRITE_TOKEN;
  let body: ArrayBuffer | undefined;
  if (request.method === "POST") {
    try {
      body = await readBoundedBody(request);
    } catch (cause) {
      if (cause instanceof ProxyBodyTooLarge) {
        return Response.json({ detail: "Request body too large" }, { status: 413 });
      }
      throw cause;
    }
  }
  try {
    const response = await fetch(target, {
      method: request.method,
      cache: "no-store",
      headers: {
        accept: "application/json",
        ...(request.method === "POST"
          ? { "content-type": request.headers.get("content-type") ?? "application/json" }
          : {}),
        ...(token ? { "x-arena-read-token": token } : {}),
        ...(request.method === "POST" && writeToken
          ? { "x-arena-write-token": writeToken }
          : {}),
      },
      body,
      signal: AbortSignal.timeout(10_000),
    });
    return new Response(response.body, {
      status: response.status,
      headers: {
        "content-type": response.headers.get("content-type") ?? "application/json",
      },
    });
  } catch (cause) {
    const timedOut = cause instanceof DOMException && cause.name === "TimeoutError";
    return Response.json(
      { detail: timedOut ? "Arena API timed out" : "Arena API unavailable" },
      { status: timedOut ? 504 : 502 },
    );
  }
}

export function GET(request: Request, context: RouteContext) {
  return proxy(request, context, process.env.ARENA_API_READ_TOKEN);
}

export function POST(request: Request, context: RouteContext) {
  return proxy(request, context, process.env.ARENA_API_READ_TOKEN);
}

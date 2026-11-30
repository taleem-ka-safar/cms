/**
 * Same-origin proxy from the browser to the Studio API.
 *
 * - The backend stays on loopback (or a private container network); only this server is
 *   exposed to the admin's browser.
 * - BACKEND_URL is read at runtime, so one build works locally and in Docker.
 * - Request bodies are buffered up to 16 MB (upload chunks are 8 MB); responses stream,
 *   so large PDF/ZIP downloads are not held in memory.
 * - Authentication, CSRF and origin checks are enforced by the backend; this proxy only
 *   forwards headers (including the HttpOnly session cookie) unchanged.
 */
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
const MAX_BODY = 16 * 1024 * 1024;
const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
  "expect",
]);

function jsonError(status: number, code: string, message: string) {
  return Response.json({ error: { code, message } }, { status, headers: { "cache-control": "no-store" } });
}

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  if (path.some((segment) => segment === ".." || segment === ".")) {
    return jsonError(400, "bad_path", "Invalid path.");
  }
  const incoming = new URL(request.url);
  const target = `${BACKEND_URL}/api/${path.map(encodeURIComponent).join("/")}${incoming.search}`;

  const headers = new Headers();
  request.headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key.toLowerCase())) headers.set(key, value);
  });
  headers.set("x-forwarded-proto", request.headers.get("x-forwarded-proto") ?? incoming.protocol.replace(":", ""));
  headers.set("x-forwarded-host", request.headers.get("host") ?? incoming.host);

  let body: ArrayBuffer | undefined;
  if (request.method !== "GET" && request.method !== "HEAD") {
    const declared = Number(request.headers.get("content-length") ?? "0");
    if (declared > MAX_BODY) return jsonError(413, "payload_too_large", "The request body is too large.");
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY) return jsonError(413, "payload_too_large", "The request body is too large.");
  }

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return jsonError(502, "backend_unavailable", "The Studio API is not reachable. Check that the backend is running.");
  }

  const responseHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    const name = key.toLowerCase();
    if (name === "set-cookie" || name === "content-encoding" || HOP_BY_HOP.has(name)) return;
    responseHeaders.set(key, value);
  });
  const length = upstream.headers.get("content-length");
  if (length && !upstream.headers.get("content-encoding")) responseHeaders.set("content-length", length);
  for (const cookie of upstream.headers.getSetCookie()) responseHeaders.append("set-cookie", cookie);

  return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers: responseHeaders });
}

export { proxy as DELETE, proxy as GET, proxy as HEAD, proxy as PATCH, proxy as POST, proxy as PUT };

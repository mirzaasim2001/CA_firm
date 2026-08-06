import { NextResponse } from "next/server";
import { API_URL, SESSION_COOKIE } from "@/lib/api";
// Side-effect only: raises Node's undici timeouts so slow local-model requests
// (bank parsing, working-paper review) don't get killed at the 5-minute default.
import "@/lib/undici-config";

/**
 * Single passthrough to the workbench API.
 *
 * Forwards the session cookie outbound and any Set-Cookie inbound, so login and
 * logout work through this route without special-casing. The path is rebuilt
 * from route segments, so a caller can't point it at another host.
 */
type Ctx = { params: Promise<{ path: string[] }> };

async function proxy(request: Request, ctx: Ctx, method: string) {
  const { path } = await ctx.params;
  const search = new URL(request.url).search;
  const target = `${API_URL}/${path.map(encodeURIComponent).join("/")}${search}`;

  const headers: Record<string, string> = { Accept: "application/json" };

  const contentType = request.headers.get("content-type");
  if (contentType) headers["Content-Type"] = contentType;

  const cookie = request.headers.get("cookie");
  if (cookie) headers.Cookie = cookie;

  const hasBody = method !== "GET" && method !== "DELETE";
  const upstream = await fetch(target, {
    method,
    headers,
    // Streams the raw body through, so multipart uploads work unchanged.
    body: hasBody ? await request.arrayBuffer() : undefined,
    cache: "no-store",
  });

  const response = new NextResponse(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type":
        upstream.headers.get("content-type") ?? "application/json",
    },
  });

  for (const raw of upstream.headers.getSetCookie?.() ?? []) {
    const match = raw.match(new RegExp(`${SESSION_COOKIE}=([^;]*)`));
    if (!match) continue;
    const value = match[1];
    if (value) {
      response.cookies.set(SESSION_COOKIE, value, {
        httpOnly: true,
        sameSite: "lax",
        secure: process.env.NODE_ENV === "production",
        path: "/",
      });
    } else {
      response.cookies.delete(SESSION_COOKIE);
    }
  }

  return response;
}

export const GET = (r: Request, c: Ctx) => proxy(r, c, "GET");
export const POST = (r: Request, c: Ctx) => proxy(r, c, "POST");
export const PUT = (r: Request, c: Ctx) => proxy(r, c, "PUT");
export const PATCH = (r: Request, c: Ctx) => proxy(r, c, "PATCH");
export const DELETE = (r: Request, c: Ctx) => proxy(r, c, "DELETE");

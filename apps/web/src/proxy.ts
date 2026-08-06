import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE } from "@/lib/api";

/**
 * Next 16 renamed `middleware` to `proxy`; same semantics.
 *
 * Presence check only - the cookie is opaque and HttpOnly. The API validates
 * every request itself; this just avoids rendering app shells for signed-out
 * visitors.
 */
export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // /api/* is the passthrough, including login - it must stay open.
  if (pathname.startsWith("/login") || pathname.startsWith("/api/")) {
    return NextResponse.next();
  }

  if (!request.cookies.get(SESSION_COOKIE)) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.searchParams.set("next", pathname);
    return NextResponse.redirect(url);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.svg).*)"],
};

// PHASE C: send visitors without a session cookie to /login (optimistic check only —
// the backend validates the session on every /api request).
import { NextResponse, type NextRequest } from "next/server";

// must match the backend's SESSION_COOKIE_NAME (a development copy on the same machine uses its own name)
const COOKIE = process.env.SESSION_COOKIE_NAME || "lawa_session";

export function proxy(request: NextRequest) {
  if (request.cookies.has(COOKIE)) return NextResponse.next();
  const url = new URL("/login", request.url);
  const next = request.nextUrl.pathname + request.nextUrl.search;
  if (next !== "/") url.searchParams.set("next", next);
  return NextResponse.redirect(url);
}

export const config = {
  // pages only: not /api (the backend answers 401 itself), not /login, not static assets
  matcher: ["/((?!api|login|_next/static|_next/image|favicon.ico).*)"],
};

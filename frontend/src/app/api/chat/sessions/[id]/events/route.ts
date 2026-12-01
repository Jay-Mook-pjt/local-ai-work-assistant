// Conversational assistant PHASE 3 — passes the answer's Server-Sent Events through without buffering.
//
// The generic /api/* rewrite (next.config.ts) works for SSE in principle, but this Route Handler makes the stream's
// handling explicit: no compression (Accept-Encoding: identity upstream, Cache-Control: no-transform downstream — the
// built-in gzip would otherwise hold chunks back), no proxy buffering (X-Accel-Buffering: no), and when the browser goes
// away the request to the backend is aborted (request.signal), which ends the backend's stream. The backend checks the
// session cookie and that the conversation is the user's own.
import { BACKEND_URL } from "@/lib/backend";

const ID = /^[0-9a-f]{32}$/;

export async function GET(request: Request, ctx: RouteContext<"/api/chat/sessions/[id]/events">) {
  const { id } = await ctx.params;
  if (!ID.test(id)) return Response.json({ detail: "잘못된 대화 ID입니다." }, { status: 422 });

  const headers: Record<string, string> = {
    accept: "text/event-stream",
    "accept-encoding": "identity",
  };
  for (const h of ["cookie", "user-agent", "x-forwarded-for"]) {
    const v = request.headers.get(h);
    if (v) headers[h] = v;
  }
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/api/chat/sessions/${id}/events`, {
      headers,
      signal: request.signal,
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "Backend 서버에 연결할 수 없습니다." }, { status: 502 });
  }
  const type = upstream.headers.get("content-type") ?? "application/json";
  if (!upstream.ok || !type.startsWith("text/event-stream")) {
    return new Response(upstream.body, {
      status: upstream.status,
      headers: { "content-type": type },
    });
  }
  return new Response(upstream.body, {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-cache, no-transform",
      "x-accel-buffering": "no",
    },
  });
}

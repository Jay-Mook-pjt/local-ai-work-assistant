// Streams work-document uploads (up to 50 MB) straight through to the backend's
// POST /api/projects/{id}/documents — the generic /api/* rewrite truncates bodies at 10 MB
// (same reason as the audio upload route). A separate /upload path keeps GET on
// /api/projects/{id}/documents going through the normal rewrite. Validation happens in the backend.
import { BACKEND_URL } from "@/lib/backend";

const ID = /^[0-9a-f]{32}$/;

export async function POST(request: Request, ctx: RouteContext<"/api/projects/[id]/documents/upload">) {
  const { id } = await ctx.params;
  if (!ID.test(id)) return Response.json({ detail: "잘못된 프로젝트 ID입니다." }, { status: 422 });

  const contentType = request.headers.get("content-type");
  if (!contentType?.startsWith("multipart/form-data") || !request.body) {
    return Response.json({ detail: "multipart/form-data 업로드만 허용됩니다." }, { status: 415 });
  }
  const headers: Record<string, string> = { "content-type": contentType };
  for (const h of ["content-length", "cookie", "x-requested-with", "user-agent", "x-forwarded-for"]) {
    const v = request.headers.get(h);
    if (v) headers[h] = v;
  }
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/api/projects/${id}/documents`, {
      method: "POST",
      headers,
      body: request.body,
      duplex: "half",
    } as RequestInit & { duplex: "half" });
  } catch {
    return Response.json({ detail: "Backend 서버에 연결할 수 없습니다." }, { status: 502 });
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}

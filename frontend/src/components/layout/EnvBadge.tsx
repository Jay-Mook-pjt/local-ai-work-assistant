"use client";

import { useEffect, useState } from "react";
import { cn } from "@/components/ui";
import { api } from "@/services/api";
import { envLabel } from "@/lib/envLabel";
import type { HealthResponse } from "@/types/health";

// Ops/dev separation PHASE 1: a development copy says so on every screen (login included), with the version and
// commit of the backend it actually talks to — and warns loudly if that backend is not a development one.
// Production builds have no NEXT_PUBLIC_APP_ENV and render nothing.
const APP_ENV = process.env.NEXT_PUBLIC_APP_ENV ?? "";

export function EnvBadge() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  useEffect(() => {
    if (APP_ENV !== "dev") return;
    let alive = true;
    const load = () => api.health().then((h) => alive && setHealth(h)).catch(() => {});
    load();
    const t = window.setInterval(load, 60_000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);
  if (APP_ENV !== "dev") return null;
  const { text, wrong } = envLabel(health);
  return (
    <div
      role="status"
      className={cn(
        "pointer-events-none fixed top-0 left-1/2 z-50 -translate-x-1/2 rounded-b-md px-3 py-0.5 text-caption font-semibold shadow-elevation-1",
        wrong ? "bg-danger text-white" : "bg-warning text-black",
      )}
    >
      {text}
    </div>
  );
}

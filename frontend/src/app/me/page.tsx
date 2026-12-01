"use client";

// Role-based workspace PHASE 4 — My Workspace (PHASE0-analysis.md §8.1): the personal dashboard, for every role.
// Developers and members also get it as their home page (/).

import { DevDashboard } from "@/components/workspace/DevDashboard";

export default function MyWorkspacePage() {
  return <DevDashboard personal />;
}

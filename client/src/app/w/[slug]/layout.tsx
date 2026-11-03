"use client";

import { RequireSession } from "@/components/require-session";
import { WorkspaceFrame } from "@/components/workspace-context";

export default function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireSession>
      <WorkspaceFrame>{children}</WorkspaceFrame>
    </RequireSession>
  );
}

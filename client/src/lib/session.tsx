"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  apiError,
  apiFetch,
  onSessionLost,
  postJson,
  refreshSession,
  setAccessToken,
  type User,
} from "./api";

export type WorkspaceSummary = {
  id: string;
  name: string;
  slug: string;
  role: "owner" | "member";
  deploy_enabled: boolean;
};

type Status = "loading" | "authenticated" | "anonymous";

type Session = {
  status: Status;
  user: User | null;
  workspaces: WorkspaceSummary[];
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);

  const clear = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setWorkspaces([]);
    setStatus("anonymous");
  }, []);

  const reload = useCallback(async () => {
    const response = await apiFetch("/me");
    if (!response.ok) {
      throw await apiError(response, "Couldn't read your account.");
    }
    const body: { user: User; workspaces: WorkspaceSummary[] } = await response.json();
    setUser(body.user);
    setWorkspaces(body.workspaces);
    setStatus("authenticated");
  }, []);

  // The access token doesn't survive a reload. The cookie does, and this trades it for a new one.
  useEffect(() => {
    let cancelled = false;
    refreshSession()
      .then(async (session) => {
        if (cancelled) return;
        if (session) {
          await reload();
        } else {
          clear();
        }
      })
      .catch(() => {
        if (!cancelled) clear();
      });
    return () => {
      cancelled = true;
    };
  }, [clear, reload]);

  useEffect(() => onSessionLost(clear), [clear]);

  const login = useCallback(
    async (email: string, password: string) => {
      const response = await postJson("/auth/login", { email, password });
      if (!response.ok) {
        throw await apiError(response, "Couldn't log in.");
      }
      const body: { access_token: string } = await response.json();
      setAccessToken(body.access_token);
      await reload();
    },
    [reload],
  );

  const logout = useCallback(async () => {
    try {
      await postJson("/auth/logout");
    } finally {
      clear();
    }
  }, [clear]);

  const value = useMemo(
    () => ({ status, user, workspaces, login, logout, reload }),
    [status, user, workspaces, login, logout, reload],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) {
    throw new Error("useSession must be used inside SessionProvider");
  }
  return session;
}

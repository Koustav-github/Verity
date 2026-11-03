// Every call to the Verity server goes through here. The access token lives only in this
// module's memory, so nothing in the page's storage can leak it. The refresh token is an
// HttpOnly cookie this code never sees, which is how a reload gets a session back.

export const API_BASE = process.env.NEXT_PUBLIC_VERITY_API ?? "http://localhost:8000";

export type User = {
  id: string;
  email: string;
  full_name: string;
};

export type SessionBody = {
  access_token: string;
  expires_in: number;
  user: User;
};

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** FastAPI sends `detail` as a string, a `{code, message}` object, or a validation list. */
export async function apiError(response: Response, fallback: string): Promise<ApiError> {
  let detail: unknown;
  try {
    detail = (await response.json()).detail;
  } catch {
    return new ApiError(fallback, response.status);
  }
  if (typeof detail === "string") {
    return new ApiError(detail, response.status);
  }
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") {
    return new ApiError(detail[0].msg.replace(/^Value error, /, ""), response.status);
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    const { message, code } = detail as { message: string; code?: string };
    return new ApiError(message, response.status, code);
  }
  return new ApiError(fallback, response.status);
}

let accessToken: string | null = null;
let refreshing: Promise<SessionBody | null> | null = null;
const sessionLostListeners = new Set<() => void>();

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function onSessionLost(listener: () => void): () => void {
  sessionLostListeners.add(listener);
  return () => {
    sessionLostListeners.delete(listener);
  };
}

/** One refresh at a time. A page starting several requests with an expired token would
 *  otherwise spend the same refresh token several times over. */
export function refreshSession(): Promise<SessionBody | null> {
  refreshing ??= (async () => {
    try {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        return null;
      }
      const body: SessionBody = await response.json();
      accessToken = body.access_token;
      return body;
    } catch {
      return null;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

function send(path: string, init: RequestInit) {
  const headers = new Headers(init.headers);
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  return fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    response = await send(path, init);
  } catch {
    throw new ApiError(`Couldn't reach the Verity server at ${API_BASE}.`, 0);
  }
  // A 401 from /auth/* is an answer about the credentials given, not an expired session.
  if (response.status !== 401 || path.startsWith("/auth/")) {
    return response;
  }

  const session = await refreshSession();
  if (!session) {
    accessToken = null;
    sessionLostListeners.forEach((listener) => listener());
    return response;
  }
  return send(path, init);
}

export function postJson(path: string, body?: unknown): Promise<Response> {
  return apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/** Only a path on this site. Mirrors the server's safe_next: the value arrives in a URL
 *  anyone can craft, and following it blindly would send people off to another site. */
export function safeNext(value: string | null | undefined): string | null {
  if (!value || !value.startsWith("/") || value.startsWith("//")) {
    return null;
  }
  if (value.includes("\\") || /[\x00-\x1f]/.test(value)) {
    return null;
  }
  return value;
}

import { API_BASE_URL, ApiError, apiListAll, apiRequest, readError, type Store, type Workspace } from "./api";
import { clearSession, readRefreshToken, readStoreId, saveStoreId, saveTokens, type TokenPair } from "./session";

export interface AuthUser {
  id: string;
  email: string | null;
  display_name: string | null;
  email_verified: boolean;
  /** Live-demo visitors: read-only, no email, signed out when guest_expires_at passes. */
  is_guest?: boolean;
  guest_expires_at?: string | null;
}

interface TokensResponse extends TokenPair {
  user: AuthUser;
}

async function post(path: string, body: unknown): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Can't reach the InsightOS API. Check that it's running, then try again.", 0);
  }
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await post(path, body);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(readError(data ?? {}, res.status, false), res.status);
  return data as T;
}

/** Emails a reset link if the address has an account (the reply is the same either way). */
export async function requestPasswordReset(email: string): Promise<void> {
  await postJson("/auth/password/forgot", { email });
}

/** Sets a new password from an emailed link and signs this browser in. */
export async function resetPassword(token: string, newPassword: string): Promise<AuthUser> {
  const tokens = await postJson<TokensResponse>("/auth/password/reset", { token, new_password: newPassword });
  saveTokens(tokens);
  await restoreStore(tokens.access_token);
  return tokens.user;
}

/** Logging out forgets the chosen store, so on the way back in pick the user's own: the first
    store of their most recent workspace that has one. Never fails the sign-in itself. */
export async function restoreStore(token: string): Promise<void> {
  if (readStoreId()) return;
  try {
    const workspaces = await apiListAll<Workspace>("/workspaces", token);
    for (const workspace of workspaces) {
      const stores = await apiListAll<Store>(`/workspaces/${workspace.id}/stores`, token, {}, 1);
      if (stores.length > 0) {
        if (!readStoreId()) saveStoreId(stores[0].id);
        return;
      }
    }
  } catch {
    // Offline or a server hiccup: the app still offers store setup.
  }
}

export async function verifyEmail(token: string): Promise<AuthUser> {
  return postJson<AuthUser>("/auth/email/verify", { token });
}

export async function fetchMe(token: string, signal?: AbortSignal): Promise<AuthUser> {
  return apiRequest<AuthUser>("/auth/me", token, { signal });
}

export async function resendVerification(token: string): Promise<void> {
  await apiRequest("/auth/email/resend-verification", token, { method: "POST" });
}

const PENDING_INVITE = "insightos_pending_invite";

/** An invitation opened while signed out, kept for this tab until the user logs in or signs up. */
export const pendingInvite = {
  read: () => (typeof window === "undefined" ? "" : window.sessionStorage.getItem(PENDING_INVITE) ?? ""),
  save: (token: string) => window.sessionStorage.setItem(PENDING_INVITE, token),
  clear: () => window.sessionStorage.removeItem(PENDING_INVITE),
};

/** The single-use token from an emailed link (it travels in the URL fragment, never to a server). */
export function tokenFromLink(): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "";
}

/** Logs in or creates an account, then keeps the tokens in this browser. */
export async function authenticate(mode: "signin" | "signup", email: string, password: string): Promise<AuthUser> {
  const res = await post(mode === "signin" ? "/auth/login" : "/auth/signup", { email, password });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(readError(body ?? {}, res.status, false), res.status);
  const tokens = body as TokensResponse;
  saveTokens(tokens);
  if (mode === "signin") await restoreStore(tokens.access_token);
  return tokens.user;
}

interface GuestResponse extends TokensResponse {
  store_id: string;
  workspace_id: string;
  expires_at: string;
}

/** Opens the synthetic demo store as a read-only guest: no account, ends after two hours. */
export async function startGuestDemo(): Promise<GuestResponse> {
  const tokens = await postJson<GuestResponse>("/auth/guest", {});
  saveTokens(tokens);
  saveStoreId(tokens.store_id);
  return tokens;
}

/** Ends this browser's session on the server too, so a copied refresh token stops working. */
export async function logOut(): Promise<void> {
  const refresh = readRefreshToken();
  clearSession();
  if (refresh) await post("/auth/logout", { refresh_token: refresh }).catch(() => undefined);
}

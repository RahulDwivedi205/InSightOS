import { API_BASE_URL, ApiError, readError } from "./api";
import { clearSession, readRefreshToken, saveTokens, type TokenPair } from "./session";

export interface AuthUser {
  id: string;
  email: string | null;
  display_name: string | null;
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

/** Logs in or creates an account, then keeps the tokens in this browser. */
export async function authenticate(mode: "signin" | "signup", email: string, password: string): Promise<AuthUser> {
  const res = await post(mode === "signin" ? "/auth/login" : "/auth/signup", { email, password });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(readError(body ?? {}, res.status, false), res.status);
  const tokens = body as TokensResponse;
  saveTokens(tokens);
  return tokens.user;
}

/** Ends this browser's session on the server too, so a copied refresh token stops working. */
export async function logOut(): Promise<void> {
  const refresh = readRefreshToken();
  clearSession();
  if (refresh) await post("/auth/logout", { refresh_token: refresh }).catch(() => undefined);
}

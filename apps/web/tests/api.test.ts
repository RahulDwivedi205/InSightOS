import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { API_BASE_URL, ApiError, apiRequest, errorMessage, queryString, readError } from "@/lib/api";
import { readAccessToken, saveTokens } from "@/lib/session";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("readError", () => {
  it("tells a signed-in user their session expired on 401", () => {
    expect(readError({ message: "Invalid token" }, 401)).toBe(
      "Your session has expired. Log in again to carry on."
    );
  });

  it("shows the API's own message on 401 when nobody is signed in (wrong password)", () => {
    expect(readError({ message: "Wrong email or password." }, 401, false)).toBe("Wrong email or password.");
  });

  it("prefers the API's message over FastAPI's detail", () => {
    expect(readError({ message: "Store not found", detail: "ignored" }, 404)).toBe("Store not found");
  });

  it("falls back to a string detail", () => {
    expect(readError({ detail: "Not allowed" }, 403)).toBe("Not allowed");
  });

  it("turns FastAPI validation errors into readable field messages", () => {
    const detail = [
      { loc: ["body", "display_name"], msg: "Field required" },
      { loc: ["query", 3], msg: "too long" },
      { msg: "bad" },
      { loc: ["body", "email"] },
    ];
    expect(readError({ detail }, 422)).toBe(
      "display name: Field required. 3: too long. Request: bad. email: invalid"
    );
  });

  it("reports the status when the body says nothing useful", () => {
    expect(readError({}, 500)).toBe("Request failed (500)");
    expect(readError({ message: 42 }, 502)).toBe("Request failed (502)");
  });
});

describe("queryString", () => {
  it("encodes the given parameters", () => {
    expect(queryString({ start: "2026-01-01", category: "Tea & Coffee" })).toBe(
      "start=2026-01-01&category=Tea+%26+Coffee"
    );
  });

  it("drops undefined and empty values", () => {
    expect(queryString({ start: "2026-01-01", end: undefined, category: "" })).toBe("start=2026-01-01");
  });

  it("is empty when nothing is set", () => {
    expect(queryString({ a: undefined })).toBe("");
  });
});

describe("errorMessage", () => {
  it("uses an Error's message", () => {
    expect(errorMessage(new ApiError("Nope", 400))).toBe("Nope");
  });

  it("has a generic fallback for anything else", () => {
    expect(errorMessage("boom")).toBe("Something went wrong. Try again.");
  });
});

describe("apiRequest", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("sends the bearer token and a JSON content type, and returns the parsed body", async () => {
    fetchMock.mockResolvedValueOnce(json({ id: "w1" }));
    const data = await apiRequest<{ id: string }>("/workspaces", "tok", { method: "POST", body: "{}" });

    expect(data).toEqual({ id: "w1" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_BASE_URL}/workspaces`);
    const headers = new Headers(init?.headers);
    expect(headers.get("Authorization")).toBe("Bearer tok");
    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("does not set a JSON content type for file uploads", async () => {
    fetchMock.mockResolvedValueOnce(json({}));
    await apiRequest("/imports", "tok", { method: "POST", body: new FormData() });
    expect(new Headers(fetchMock.mock.calls[0][1]?.headers).has("Content-Type")).toBe(false);
  });

  it("throws an ApiError carrying the API's message and status", async () => {
    fetchMock.mockResolvedValueOnce(json({ message: "Store not found" }, 404));
    const err = await apiRequest("/stores/x", "tok").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ message: "Store not found", status: 404 });
  });

  it("explains an unreachable API with status 0", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(apiRequest("/health", "tok")).rejects.toMatchObject({ status: 0 });
  });

  it("refreshes an expired access token once and retries the request", async () => {
    saveTokens({ access_token: "old", refresh_token: "r1" });
    fetchMock
      .mockResolvedValueOnce(json({ message: "expired" }, 401))
      .mockResolvedValueOnce(json({ access_token: "new", refresh_token: "r2" }))
      .mockResolvedValueOnce(json({ ok: true }));

    await expect(apiRequest("/auth/me", "old")).resolves.toEqual({ ok: true });

    expect(fetchMock.mock.calls[1][0]).toBe(`${API_BASE_URL}/auth/refresh`);
    expect(new Headers(fetchMock.mock.calls[2][1]?.headers).get("Authorization")).toBe("Bearer new");
    expect(readAccessToken()).toBe("new");
  });
});

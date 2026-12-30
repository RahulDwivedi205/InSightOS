import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  clearSession,
  readAccessToken,
  readRefreshToken,
  readStoreId,
  saveStoreId,
  saveToken,
  saveTokens,
  useSession,
} from "@/lib/session";

describe("session storage", () => {
  it("keeps both tokens from a login", () => {
    saveTokens({ access_token: "a1", refresh_token: "r1" });
    expect(readAccessToken()).toBe("a1");
    expect(readRefreshToken()).toBe("r1");
  });

  it("a pasted developer token is trimmed and drops any refresh token", () => {
    saveTokens({ access_token: "a1", refresh_token: "r1" });
    saveToken("  dev-token \n");
    expect(readAccessToken()).toBe("dev-token");
    expect(readRefreshToken()).toBe("");
  });

  it("clearing the session forgets the tokens and the chosen store", () => {
    saveTokens({ access_token: "a1", refresh_token: "r1" });
    saveStoreId("store-1");
    clearSession();
    expect([readAccessToken(), readRefreshToken(), readStoreId()]).toEqual(["", "", ""]);
  });

  it("saving an empty or null store id removes it", () => {
    saveStoreId("store-1");
    saveStoreId("   ");
    expect(readStoreId()).toBe("");
    saveStoreId("store-2");
    saveStoreId(null);
    expect(window.localStorage.getItem("insightos_store_id")).toBeNull();
  });
});

describe("useSession", () => {
  it("is ready in the browser and updates when the session changes", () => {
    const { result } = renderHook(() => useSession());
    expect(result.current).toEqual({ token: "", storeId: "", ready: true });

    act(() => {
      saveTokens({ access_token: "a1", refresh_token: "r1" });
      saveStoreId("store-1");
    });
    expect(result.current).toEqual({ token: "a1", storeId: "store-1", ready: true });

    act(() => clearSession());
    expect(result.current.token).toBe("");
    expect(result.current.storeId).toBe("");
  });

  it("picks up changes another tab makes", () => {
    const { result } = renderHook(() => useSession());
    act(() => {
      window.localStorage.setItem("insightos_token", "from-other-tab");
      window.dispatchEvent(new StorageEvent("storage", { key: "insightos_token" }));
    });
    expect(result.current.token).toBe("from-other-tab");
  });
});

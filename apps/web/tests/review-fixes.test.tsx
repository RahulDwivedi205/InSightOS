import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StoreForm } from "@/features/settings/store-form";
import { Team } from "@/features/settings/team";
import { ApiError, apiListAll, apiRequest, type Store } from "@/lib/api";
import { saveTokens } from "@/lib/session";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const STORE: Store = {
  id: "s1",
  workspace_id: "w1",
  name: "Shop",
  currency: "INR",
  timezone: "Asia/Kolkata",
  data_version: 1,
  version: 4,
  created_at: "2026-12-01T00:00:00Z",
};

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  saveTokens({ access_token: "tok", refresh_token: "ref" });
});
afterEach(() => vi.unstubAllGlobals());

describe("API client", () => {
  it("follows next_cursor until the last page", async () => {
    fetchMock
      .mockResolvedValueOnce(json({ items: [1, 2], next_cursor: "c1" }))
      .mockResolvedValueOnce(json({ items: [3], next_cursor: null }));
    expect(await apiListAll<number>("/workspaces", "tok")).toEqual([1, 2, 3]);
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/workspaces\?limit=100$/);
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/workspaces\?limit=100&cursor=c1$/);
  });

  it("keeps the API's error code and details", async () => {
    fetchMock.mockResolvedValueOnce(
      json({ code: "edit_conflict", message: "Changed", request_id: "r", details: { current: STORE } }, 409)
    );
    const err = (await apiRequest("/stores/s1", "tok", { method: "PATCH", body: "{}" }).catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("edit_conflict");
    expect((err.details as { current: Store }).current.version).toBe(4);
  });

  it("treats 204 No Content as success", async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(apiRequest("/workspaces/w1/members/u1", "tok", { method: "DELETE" })).resolves.toBeUndefined();
  });
});

describe("StoreForm", () => {
  it("saves the trimmed name with the version it was loaded from", async () => {
    const onSave = vi.fn();
    render(<StoreForm store={STORE} busy={false} onSave={onSave} />);
    const name = screen.getByLabelText("Store Name");
    await userEvent.clear(name);
    await userEvent.type(name, "  New name  ");
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(onSave).toHaveBeenCalledWith("New name", "Asia/Kolkata", 4);
  });

  it("won't submit a blank name", async () => {
    const onSave = vi.fn();
    render(<StoreForm store={STORE} busy={false} onSave={onSave} />);
    const name = screen.getByLabelText("Store Name");
    await userEvent.clear(name);
    await userEvent.type(name, "   ");
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(onSave).not.toHaveBeenCalled();
    expect(name).toBeInvalid();
  });
});

function teamApi(role: "owner" | "viewer") {
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^.*\/api\/v1/, "");
    if (path === "/auth/me") return json({ id: "me", email: "me@x.co", display_name: null, email_verified: true });
    if (path.startsWith("/workspaces?")) return json({ items: [{ id: "w1", name: "W", role, created_at: "" }], next_cursor: null });
    if (path.startsWith("/workspaces/w1/members"))
      return json({
        items: [
          { user_id: "me", email: "me@x.co", display_name: null, role, joined_at: "" },
          { user_id: "u2", email: "bo@x.co", display_name: null, role: "editor", joined_at: "" },
        ],
        next_cursor: null,
      });
    if (path.startsWith("/workspaces/w1/invitations") && init?.method === "POST")
      return json({ id: "i1", workspace_id: "w1", email: "new@x.co", role: "editor", status: "pending", expires_at: "", created_at: "", accept_url: "http://app/invite#token=abc" }, 201);
    if (path.startsWith("/workspaces/w1/invitations")) return json({ items: [], next_cursor: null });
    return json({}, 404);
  });
}

describe("Team", () => {
  it("lets an owner invite and shows the link to share", async () => {
    teamApi("owner");
    render(<Team workspaceId="w1" />);
    expect(await screen.findByText("bo@x.co")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Invite by Email"), "new@x.co");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "editor");
    await userEvent.click(screen.getByRole("button", { name: "Send Invite" }));

    expect(await screen.findByText("Invitation sent to new@x.co as editor.")).toBeInTheDocument();
    expect(screen.getByText("http://app/invite#token=abc")).toBeInTheDocument();
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(post![1].body)).toEqual({ email: "new@x.co", role: "editor" });
  });

  it("shows a viewer the team without owner controls, and lets them leave", async () => {
    teamApi("viewer");
    render(<Team workspaceId="w1" />);
    expect(await screen.findByText("bo@x.co")).toBeInTheDocument();
    expect(screen.queryByLabelText("Invite by Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Leave" })).toBeInTheDocument());
  });
});

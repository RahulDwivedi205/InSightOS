import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthForm } from "@/features/auth/auth-form";
import { ApiError } from "@/lib/api";
import { authenticate } from "@/lib/auth";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
const invite = { token: "" };
vi.mock("@/lib/auth", () => ({ authenticate: vi.fn(), pendingInvite: { read: () => invite.token } }));

const authenticateMock = vi.mocked(authenticate);

async function fillIn(email: string, password: string) {
  await userEvent.type(screen.getByLabelText("Email"), email);
  await userEvent.type(screen.getByLabelText("Password"), password);
}

describe("AuthForm", () => {
  beforeEach(() => {
    push.mockReset();
    authenticateMock.mockReset();
    invite.token = "";
  });

  it("renders the log-in form with a password reset link", () => {
    render(<AuthForm mode="signin" />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Welcomeback");
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "current-password");
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/forgot-password");
    expect(screen.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/signup");
  });

  it("renders the sign-up form without a reset link", () => {
    render(<AuthForm mode="signup" />);
    expect(screen.getByRole("button", { name: "Sign up" })).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "new-password");
    expect(screen.queryByRole("link", { name: "Forgot password?" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
  });

  it("requires an email and a password", async () => {
    render(<AuthForm mode="signin" />);
    expect(screen.getByLabelText("Email")).toBeRequired();
    expect(screen.getByLabelText("Password")).toBeRequired();
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(screen.getByLabelText("Email")).toBeInvalid();
  });

  it("logs in and goes to the dashboard", async () => {
    authenticateMock.mockResolvedValueOnce({ id: "u1", email: "a@b.co", display_name: null, email_verified: true });
    render(<AuthForm mode="signin" />);
    await fillIn("a@b.co", "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(authenticateMock).toHaveBeenCalledWith("signin", "a@b.co", "correct horse");
    expect(await screen.findByRole("status")).toHaveTextContent("Signed in.");
    expect(push).toHaveBeenCalledWith("/dashboard");
  });

  it("goes back to a pending invitation after logging in", async () => {
    invite.token = "invite-token";
    authenticateMock.mockResolvedValueOnce({ id: "u1", email: "a@b.co", display_name: null, email_verified: true });
    render(<AuthForm mode="signin" />);
    await fillIn("a@b.co", "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Signed in.");
    expect(push).toHaveBeenCalledWith("/invite");
  });

  it("sends a new account to onboarding", async () => {
    authenticateMock.mockResolvedValueOnce({ id: "u1", email: "a@b.co", display_name: null, email_verified: false });
    render(<AuthForm mode="signup" />);
    await fillIn("a@b.co", "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
    expect(push).toHaveBeenCalledWith("/onboarding");
  });

  it("shows the API's error and stays on the page", async () => {
    authenticateMock.mockRejectedValueOnce(new ApiError("Wrong email or password.", 401));
    render(<AuthForm mode="signin" />);
    await fillIn("a@b.co", "nope");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password.");
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Log in" })).toBeEnabled();
  });

  it("disables the button while signing in", async () => {
    let finish!: () => void;
    authenticateMock.mockReturnValueOnce(
      new Promise((resolve) => {
        finish = () => resolve({ id: "u1", email: "a@b.co", display_name: null, email_verified: true });
      })
    );
    render(<AuthForm mode="signin" />);
    await fillIn("a@b.co", "pw");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(screen.getByRole("button", { name: "One moment" })).toBeDisabled();
    finish();
    expect(await screen.findByRole("button", { name: "Log in" })).toBeEnabled();
  });
});

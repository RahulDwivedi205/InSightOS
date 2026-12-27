import { useState } from "react";
import { authenticate } from "@/lib/auth";
import { useAction } from "@/lib/use-action";

export type AuthMode = "signin" | "signup";

/** Email sign-in and sign-up, shared by the login pages and store setup. */
export function useSignIn(onSignedIn?: () => void) {
  const [status, setStatus] = useState<string | null>(null);
  const { busy, error, run } = useAction();

  const submit = (mode: AuthMode, email: string, password: string) =>
    run(async () => {
      setStatus(null);
      await authenticate(mode, email, password);
      setStatus(mode === "signin" ? "Signed in." : "Account created.");
      onSignedIn?.();
    });

  return { submit, busy, error, status };
}

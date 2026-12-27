import { useState } from "react";
import { loadSupabase, saveToken } from "@/lib/session";
import { useAction } from "@/lib/use-action";

export type AuthMode = "signin" | "signup";

/** Email sign-in and sign-up, shared by the login pages and store setup. */
export function useSignIn(onSignedIn?: () => void) {
  const [status, setStatus] = useState<string | null>(null);
  const { busy, error, run } = useAction();

  const submit = (mode: AuthMode, email: string, password: string) =>
    run(async () => {
      setStatus(null);
      const { auth } = await loadSupabase();
      const { data, error: refused } =
        mode === "signin"
          ? await auth.signInWithPassword({ email, password })
          : await auth.signUp({ email, password });
      if (refused) throw refused;
      if (!data.session) {
        setStatus("Check your email to confirm your account.");
        return;
      }
      saveToken(data.session.access_token);
      setStatus("Signed in.");
      onSignedIn?.();
    });

  return { submit, busy, error, status };
}

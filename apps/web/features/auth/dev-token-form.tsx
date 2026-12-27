import { useState } from "react";
import { TextField } from "@/components/ui";
import { devTokenAllowed, saveToken } from "@/lib/session";

/** Local testing only: lets a developer paste an access token instead of logging in. */
export function DevTokenForm({ onSaved }: { onSaved?: () => void }) {
  const [token, setToken] = useState("");
  const [saved, setSaved] = useState(false);
  if (!devTokenAllowed) return null;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        saveToken(token);
        setToken("");
        setSaved(true);
        onSaved?.();
      }}
    >
      <div className="flex items-end gap-2">
        <TextField
          id="token"
          label="Bearer token (dev only)"
          type="password"
          required
          autoComplete="off"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder="Paste an access token"
          className="min-w-0 flex-1"
        />
        <button type="submit" className="btn btn-line">
          Save
        </button>
      </div>
      {saved && (
        <p role="status" className="mt-2 text-[14px] font-medium text-moss">
          Token saved in this browser.
        </p>
      )}
    </form>
  );
}

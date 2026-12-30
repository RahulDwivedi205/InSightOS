import { useState } from "react";
import { Panel, SelectField, TextField } from "@/components/ui";
import type { Store } from "@/lib/api";
import { TIMEZONES, withCurrent } from "@/lib/options";

export function StoreForm({
  store,
  busy,
  onSave,
}: {
  store: Store;
  busy: boolean;
  onSave: (name: string, timezone: string, version: number) => void;
}) {
  const [name, setName] = useState(store.name);
  const [timezone, setTimezone] = useState(store.timezone);
  return (
    <Panel title="Store">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(name.trim(), timezone, store.version);
        }}
        className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-[1.3fr_1fr_auto]"
      >
        <TextField
          id="store-name"
          label="Store Name"
          required
          maxLength={120}
          pattern=".*\S.*"
          title="The store name can't be blank."
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <SelectField
          id="store-timezone"
          label="Reporting Timezone"
          value={timezone}
          onChange={(e) => setTimezone(e.target.value)}
          options={withCurrent(TIMEZONES, store.timezone)}
        />
        <button type="submit" disabled={busy} className="btn btn-dark justify-self-start">
          Save Changes
        </button>
      </form>
      <p className="mt-5 text-[14px] text-smoke">
        Single currency: <strong className="text-ink">{store.currency}</strong>. Current data version:
        v{store.data_version}.
      </p>
    </Panel>
  );
}

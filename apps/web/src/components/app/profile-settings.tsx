"use client";

import { useState, type FormEvent } from "react";
import { PROFILE_NOT_LOADED, useProfileSettings } from "@/components/app/odds-format";
import { Button, Field, SelectField } from "@/components/ui/primitives";
import { formatMoney } from "@/lib/format";
import { profileChanges, type Profile, type ProfileOptions, type ProfileUpdate } from "@/lib/profile";

export const PROFILE_SYNC_NOTE = "Saved to your account. A change shows on your other devices the next time they open OddVex or return to it.";
export const STATE_NOTE =
  "Used to hide features that depend on state rules. OddVex does not check your location, and choosing a state does not mean sports betting is legal there.";
export const NO_STATE_NOTE = "No state is set, so features that depend on state rules stay hidden.";
export const IMPLIED_NOTE = "Implied % is 1 divided by the decimal price. It includes the sportsbook's margin, so it is not the chance of winning.";
export const UNIT_SIZE_NOTE = "Your usual stake, in US dollars. It is not a limit, and OddVex never places a bet.";

/** What the user has edited and not saved yet. A field that is not here shows the document held now. */
type Edits = { state?: Profile["state"]; books_held?: string[]; unit_size?: string };

/**
 * State, sportsbooks and unit size (P0.4). Save sends only the fields the user edited that differ from the document
 * held now (`profileChanges`), never the whole form: a form left open while another device changed something else
 * cannot put that back. The odds format is the toggle above, which saves at once.
 */
export function ProfileSettingsForm({ options }: { options: ProfileOptions | null }) {
  const { profile, update, saveError } = useProfileSettings();
  const [edits, setEdits] = useState<Edits>({});
  const [status, setStatus] = useState<string | null>(null);
  const [unitError, setUnitError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!profile || !options) return <p className="p-4 text-sm text-muted sm:p-5">{PROFILE_NOT_LOADED}</p>;

  const state = edits.state ?? profile.state;
  const books = edits.books_held ?? profile.books_held;
  const unitText = edits.unit_size ?? (profile.unit_size === null ? "" : String(profile.unit_size));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const wanted: ProfileUpdate = {};
    if (edits.state !== undefined) wanted.state = edits.state;
    if (edits.books_held !== undefined) wanted.books_held = edits.books_held;
    if (edits.unit_size !== undefined) {
      const text = edits.unit_size.trim().replace(/[$,]/g, "");
      const value = Number(text);
      if (text === "") wanted.unit_size = null;
      else if (!Number.isFinite(value) || value <= 0) return setUnitError("Enter an amount greater than zero, or leave it empty.");
      else if (value > 1_000_000) return setUnitError("Enter an amount of $1,000,000 or less.");
      else wanted.unit_size = value;
    }
    setUnitError(null);
    const change = profileChanges(profile, wanted);
    if (Object.keys(change).length === 0) {
      setEdits({});
      return setStatus("Nothing to save.");
    }
    setBusy(true);
    setStatus(null);
    const saved = await update(change);
    setBusy(false);
    if (saved) {
      setEdits({});
      setStatus("Saved.");
    }
  }

  function toggleBook(key: string, on: boolean) {
    const rest = books.filter((book) => book !== key);
    setEdits((current) => ({ ...current, books_held: on ? [...rest, key] : rest }));
  }

  return (
    <form onSubmit={save} className="space-y-5 p-4 sm:p-5">
      <div>
        <SelectField
          id="profile-state"
          label="State"
          value={state}
          aria-describedby="profile-state-note"
          onChange={(event) => setEdits((current) => ({ ...current, state: event.target.value as Profile["state"] }))}
        >
          <option value={options.unknown_state}>Not set</option>
          {options.states.map((option) => (
            <option key={option.code} value={option.code}>
              {option.name}
            </option>
          ))}
        </SelectField>
        <p id="profile-state-note" className="mt-1 text-sm text-muted">
          {profile.state === "unknown" ? `${NO_STATE_NOTE} ${STATE_NOTE}` : STATE_NOTE}
        </p>
      </div>

      <fieldset>
        <legend className="mb-1.5 text-sm font-medium">Sportsbooks you use</legend>
        <ul className="grid gap-x-4 sm:grid-cols-2">
          {options.books.map((book) => (
            <li key={book.key}>
              <label className="flex min-h-11 cursor-pointer items-center gap-3">
                <input
                  type="checkbox"
                  checked={books.includes(book.key)}
                  onChange={(event) => toggleBook(book.key, event.target.checked)}
                  className="size-5 accent-[var(--ov-accent)]"
                />
                <span>{book.name}</span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>

      <Field
        id="profile-unit-size"
        label="Unit size ($)"
        inputMode="decimal"
        placeholder="25"
        value={unitText}
        hint={`${UNIT_SIZE_NOTE}${profile.unit_size === null ? " No unit size is set." : ` Saved: ${formatMoney(profile.unit_size)}.`}`}
        error={unitError ?? undefined}
        onChange={(event) => setEdits((current) => ({ ...current, unit_size: event.target.value }))}
      />

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving" : "Save"}
        </Button>
        <p role="status" className="text-sm text-muted">
          {saveError ?? status}
        </p>
      </div>
    </form>
  );
}

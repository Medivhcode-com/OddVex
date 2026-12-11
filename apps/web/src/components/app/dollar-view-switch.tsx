"use client";

import { useId, useState } from "react";
import { useRouter } from "next/navigation";
import { useProfileSettings } from "@/components/app/odds-format";

export const DOLLAR_VIEW_NOTE =
  "Shows every price on the odds, value, prop, tracker and calculator screens as dollars risked and won per $100, and the expected cost against a fair price. The fair price is a consensus estimate of the sportsbooks, or the figures you enter, not a prediction. Saved to your account.";

/**
 * Dollar View (F06): a switch saved to the profile, shown only when the account's document holds the setting (the
 * `dollar_view` flag is on) and the entitlements document allows it. It sends `{dollar_view}` and nothing else, then
 * re-renders the server pages, which ask the API for the amounts on their next read.
 */
export function DollarViewSwitch() {
  const { profile, update } = useProfileSettings();
  const router = useRouter();
  const noteId = useId();
  const [busy, setBusy] = useState(false);
  if (!profile || typeof profile.dollar_view !== "boolean") return null;
  const on = profile.dollar_view;
  return (
    <div>
      <label className="flex min-h-11 cursor-pointer items-center justify-between gap-4">
        <span>Dollar View</span>
        <input
          type="checkbox"
          role="switch"
          aria-checked={on}
          aria-describedby={noteId}
          checked={on}
          disabled={busy}
          onChange={async (event) => {
            setBusy(true);
            const saved = await update({ dollar_view: event.target.checked });
            setBusy(false);
            if (saved) router.refresh();
          }}
          className="size-5 accent-[var(--ov-accent)]"
        />
      </label>
      <p id={noteId} className="mt-1 text-sm text-muted">
        {DOLLAR_VIEW_NOTE}
      </p>
    </div>
  );
}

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { OddsFormatProvider, PROFILE_NOT_LOADED } from "@/components/app/odds-format";
import { ProfileSettingsForm } from "@/components/app/profile-settings";
import { CLEAR_MODE_LABEL } from "@/lib/clear-mode";
import type { Profile, ProfileOptions } from "@/lib/profile";

/**
 * F08: the Settings form's Clear Mode switch, rendered as the page renders it (the provider holding the server's
 * profile document). A profile in Clear Mode can always leave it: the switch is shown when the page could not offer
 * it (the entitlements read failed) and when the options could not be read at all. Synthetic documents only.
 */
const PROFILE: Profile = {
  version: 3,
  updated_at: null,
  state: "unknown",
  books_held: [],
  odds_format: null,
  unit_size: null,
  display_mode: "standard",
  quiet: { on: false, source: null, since: null, until: null },
  plan_mode: "off",
};
const OPTIONS: ProfileOptions = {
  books: [{ key: "northline", name: "Northline" }],
  data_mode: "synthetic",
  display_modes: ["standard", "clear"],
  max_books_held: 25,
  max_unit_size: 1_000_000,
  odds_formats: ["american", "decimal", "implied_probability"],
  states: [{ code: "NJ", name: "New Jersey" }],
  unknown_state: "unknown",
} as ProfileOptions;

function settings(displayMode: "standard" | "clear", options: ProfileOptions | null, offerClear: boolean): string {
  const profile = { ...PROFILE, display_mode: displayMode };
  return renderToStaticMarkup(
    createElement(
      OddsFormatProvider,
      // The child goes in createElement's third argument, which the props type does not see.
      { cookie: undefined, flagOn: true, load: { state: "ready", profile } } as Parameters<typeof OddsFormatProvider>[0],
      createElement(ProfileSettingsForm, { options, offerClear }),
    ),
  );
}

const SWITCH = 'role="switch"';

describe("the Settings form's Clear Mode switch", () => {
  it("is shown to a profile in Clear Mode when the options could not be read, with the not-loaded message", () => {
    const html = settings("clear", null, false);
    expect(html).toContain(SWITCH);
    expect(html).toContain(CLEAR_MODE_LABEL);
    expect(html).toContain('checked=""');
    expect(html).toContain(PROFILE_NOT_LOADED);
    // The rest of the panel needs the options and is not shown.
    expect(html).not.toContain("Sportsbooks you use");
  });

  it("is shown to a profile in Clear Mode when the page could not offer it (the entitlements read failed)", () => {
    const html = settings("clear", OPTIONS, false);
    expect(html).toContain(SWITCH);
    expect(html).toContain("Sportsbooks you use");
  });

  it("is shown to a standard profile only when the page offers it", () => {
    expect(settings("standard", OPTIONS, true)).toContain(SWITCH);
    expect(settings("standard", OPTIONS, false)).not.toContain(SWITCH);
  });

  it("leaves a standard profile without options as it was before F08: the message alone", () => {
    const html = settings("standard", null, false);
    expect(html).not.toContain(SWITCH);
    expect(html).toBe(`<p class="p-4 text-sm text-muted sm:p-5">${PROFILE_NOT_LOADED}</p>`);
  });
});

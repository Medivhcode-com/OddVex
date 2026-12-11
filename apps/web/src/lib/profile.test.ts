import { describe, expect, it } from "vitest";
import { accountOddsFormat, activeOddsFormat, cookieFormat, displayModeOf, newerProfile, normaliseProfile, profileChanges, type Profile, type ProfileLoad } from "./profile";

const NOTHING_SET: Profile = {
  version: 0,
  updated_at: null,
  state: "unknown",
  books_held: [],
  odds_format: null,
  unit_size: null,
  display_mode: "standard",
  quiet: { on: false, source: null, since: null, until: null },
  plan_mode: "off",
};
const at = (version: number, extra: Partial<Profile> = {}): Profile => ({ ...NOTHING_SET, version, ...extra });

describe("newerProfile", () => {
  it.each([
    ["nothing held", null, at(1), "incoming"],
    ["a higher version", at(1), at(2), "incoming"],
    ["a lower version (an answer that arrived late)", at(3), at(2), "held"],
    // Same version, same stored row: the later answer is the fresher one.
    ["the same version after a quiet ended", at(4, { quiet: { on: true, source: "plan", since: "s", until: "u" } }), at(4), "incoming"],
    ["the same version after the provider dropped a book", at(4, { books_held: ["a", "gone"] }), at(4, { books_held: ["a"] }), "incoming"],
  ] as const)("keeps the right document for %s", (_, held, incoming, kept) => {
    expect(newerProfile(held, incoming)).toBe(kept === "held" ? held : incoming);
  });
});

describe("normaliseProfile", () => {
  it("reads a value a later build added as the default", () => {
    const later = { ...at(2), odds_format: "fractional", display_mode: "large_print", plan_mode: "paused" } as unknown as Profile;
    expect(normaliseProfile(later)).toEqual({ ...at(2), odds_format: null, display_mode: "standard", plan_mode: "off" });
  });
  it("keeps Clear Mode (F08), which the server answers only while it is available", () => {
    expect(normaliseProfile(at(3, { display_mode: "clear" })).display_mode).toBe("clear");
  });
  it("keeps quiet and plan state as the server sent them", () => {
    const doc = at(5, { plan_mode: "on", quiet: { on: true, source: "user", since: "s", until: null } });
    expect(normaliseProfile(doc)).toEqual(doc);
  });
});

describe("cookieFormat", () => {
  it("accepts implied % from the cookie only while the flag is on", () => {
    expect(cookieFormat("implied_probability", true)).toBe("implied_probability");
    expect(cookieFormat("implied_probability", false)).toBe("american");
    expect(cookieFormat("decimal", false)).toBe("decimal");
    expect(cookieFormat("fractional", true)).toBe("american");
    expect(cookieFormat(undefined, true)).toBe("american");
  });
});

describe("activeOddsFormat", () => {
  const ready = (profile: Profile): ProfileLoad => ({ state: "ready", profile });
  it.each([
    ["flag off: the cookie, two formats", false, { state: "off" }, "decimal", "decimal", true],
    ["flag off: an implied % cookie reads as American", false, { state: "off" }, "implied_probability", "american", true],
    ["flag on, signed out: the cookie", true, { state: "off" }, "implied_probability", "implied_probability", true],
    ["flag on, the profile could not be loaded: the cookie, not offered", true, { state: "error" }, "decimal", "decimal", false],
    ["flag on, nothing set on the account: the cookie", true, ready(at(0)), "decimal", "decimal", true],
    // Saving only a state (or a quiet written on the server) creates the row at version 1 with no format.
    ["flag on, another setting saved, no format chosen: the cookie", true, ready(at(1, { state: "PA" })), "decimal", "decimal", true],
    ["flag on, a quiet and Plan Mode written, no format chosen: the cookie", true, ready(at(3, { plan_mode: "on" })), "implied_probability", "implied_probability", true],
    ["flag on, the account holds a choice: the account's", true, ready(at(3, { odds_format: "implied_probability" })), "decimal", "implied_probability", true],
    ["flag on, the account holds American: the account's", true, ready(at(1, { odds_format: "american" })), "decimal", "american", true],
  ] as const)("%s", (_, flagOn, load, cookie, format, available) => {
    expect(activeOddsFormat({ flagOn, load: load as ProfileLoad, cookie })).toEqual({ format, available });
  });
});

describe("accountOddsFormat", () => {
  it("is null until a format is chosen, whatever the version", () => {
    expect(accountOddsFormat(null)).toBeNull();
    expect(accountOddsFormat(at(0))).toBeNull();
    expect(accountOddsFormat(at(1, { state: "PA" }))).toBeNull();
    expect(accountOddsFormat(at(9, { quiet: { on: true, source: "plan", since: "s", until: null } }))).toBeNull();
    expect(accountOddsFormat({ ...at(2), odds_format: "fractional" } as unknown as Profile)).toBeNull();
  });
  it("is the account's format once one is chosen", () => {
    expect(accountOddsFormat(at(1, { odds_format: "american" }))).toBe("american");
    expect(accountOddsFormat(at(4, { odds_format: "decimal" }))).toBe("decimal");
  });
});

describe("profileChanges", () => {
  const held = at(4, { state: "NJ", books_held: ["northline", "summit"], unit_size: 25 });
  it("sends nothing when nothing changed", () => {
    expect(profileChanges(held, {})).toEqual({});
    expect(profileChanges(held, { state: "NJ", books_held: ["summit", "northline"], unit_size: 25 })).toEqual({});
  });
  it("sends only the fields the user changed, never the rest of the form", () => {
    expect(profileChanges(held, { unit_size: 30 })).toEqual({ unit_size: 30 });
    expect(profileChanges(held, { state: "PA", unit_size: 25 })).toEqual({ state: "PA" });
    expect(profileChanges(held, { books_held: ["kestrel"] })).toEqual({ books_held: ["kestrel"] });
    expect(profileChanges(held, { unit_size: null })).toEqual({ unit_size: null });
    expect(profileChanges(held, { display_mode: "clear" })).toEqual({ display_mode: "clear" });
    expect(profileChanges(held, { display_mode: "standard" })).toEqual({});
  });
  it("compares with the document held now: an edit equal to what another device already saved is not sent", () => {
    // The phone set NJ and two books after this form opened; the web user picked NJ too and typed a unit size.
    // (That an untouched field is never sent at all is the form's Edits model, proved in e2e/profile.spec.ts.)
    const fresh = at(6, { state: "NJ", books_held: ["northline", "summit"] });
    expect(profileChanges(fresh, { state: "NJ", books_held: ["summit", "northline"], unit_size: 25 })).toEqual({ unit_size: 25 });
  });
});

describe("displayModeOf", () => {
  it("is clear only when the document the page shows says clear", () => {
    expect(displayModeOf(null)).toBe("standard");
    expect(displayModeOf(at(1))).toBe("standard");
    expect(displayModeOf(at(2, { display_mode: "clear" }))).toBe("clear");
    expect(displayModeOf({ ...at(2), display_mode: "large_print" } as unknown as Profile)).toBe("standard");
  });
});

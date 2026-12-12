import { describe, expect, it } from "vitest";
import type { Schemas } from "@oddvex/types";
import { flagsForPath } from "./site";
import { afterSignupPath, booksHeldNote, COPY, confirmBody, initialReview, moreNote, onboardingOn, parseUnit, saveLabel, teamsWatchedNote, toggle, unitSource, type Proposal } from "./onboarding";

const PROFILE = {
  version: 0,
  state: "unknown",
  books_held: ["harborline"],
  odds_format: null,
  unit_size: null,
  display_mode: "standard",
  plan_mode: "off",
  updated_at: null,
} as unknown as Schemas["ProfileSettingsOut"];

const UNIT = { amount: 22.5, sample_size: 10, reason: null, bets_from: "2026-02-21T16:30:00Z", bets_to: "2026-03-12T16:30:00Z", method: "m" };

const PROPOSAL = {
  source: "bets",
  books: [{ key: "northline", name: "Northline", bets: 1 }],
  teams: [
    { team_id: "team_a", name: "A", league: "nba", bets: 1 },
    { team_id: "team_b", name: "B", league: "nhl", bets: 1 },
  ],
  unit_size: UNIT,
} as unknown as Proposal;

describe("afterSignupPath", () => {
  it("goes to the welcome page only when both flags are on", () => {
    expect(afterSignupPath({ onboarding: true, profile_settings: true }, "/app/tracker")).toBe("/app/welcome?next=%2Fapp%2Ftracker");
    expect(afterSignupPath({ onboarding: true }, "/app/tracker")).toBe("/app/tracker");
    expect(afterSignupPath({ profile_settings: true }, "/app")).toBe("/app");
  });

  it("keeps the old redirect when the flags could not be read", () => {
    expect(afterSignupPath({}, "/app/check")).toBe("/app/check");
    expect(onboardingOn({})).toBe(false);
  });
});

describe("the welcome page", () => {
  it("is a real 404 unless both flags are on", () => {
    expect(flagsForPath("/app/welcome")).toEqual(["onboarding", "profile_settings"]);
    expect(flagsForPath("/app/welcome/")).toEqual(["onboarding", "profile_settings"]);
  });
});

describe("the review form", () => {
  it("starts from the stored state, every proposal ticked and the proposed stake", () => {
    expect(initialReview(PROPOSAL, PROFILE)).toEqual({ state: "unknown", books: ["northline"], teams: ["team_a", "team_b"], unit: "22.50" });
  });

  it("keeps the offered order when ticking", () => {
    const order = ["team_a", "team_b", "team_c"];
    expect(toggle(["team_c"], "team_a", true, order)).toEqual(["team_a", "team_c"]);
    expect(toggle(["team_a", "team_c"], "team_a", false, order)).toEqual(["team_c"]);
  });
});

describe("confirmBody", () => {
  it("sends only the changed fields, the ticked books and the ticked teams", () => {
    const review = { state: "NJ" as const, books: ["northline"], teams: ["team_b"], unit: "22.50" };
    expect(confirmBody(review, PROFILE)).toEqual({
      body: { profile: { state: "NJ", unit_size: 22.5 }, books_add: ["northline"], watchlist: [{ kind: "team", ref_id: "team_b" }] },
    });
  });

  it("leaves out a field that equals the stored one", () => {
    const stored = { ...PROFILE, state: "NJ", unit_size: 22.5 } as Schemas["ProfileSettingsOut"];
    const review = { state: "NJ" as const, books: [], teams: ["team_a"], unit: "$22.50" };
    expect(confirmBody(review, stored)).toEqual({ body: { watchlist: [{ kind: "team", ref_id: "team_a" }] } });
  });

  it("sends nothing when nothing is ticked or changed", () => {
    expect(confirmBody({ state: "unknown", books: [], teams: [], unit: "" }, PROFILE)).toEqual({ body: null });
  });

  it("refuses a stake the API would refuse, before any request", () => {
    expect(confirmBody({ state: "unknown", books: [], teams: [], unit: "0" }, PROFILE)).toEqual({ error: "Enter an amount greater than zero, or leave it empty." });
    expect(parseUnit("1000000.01")).toEqual({ error: "Enter an amount of $1,000,000 or less." });
    expect(parseUnit("1,250")).toEqual({ value: 1250 });
  });

  it("refuses fractions of a cent, as the API does, and anything that is not an amount", () => {
    const cents = { error: "Enter an amount in dollars and cents, like 25 or 22.50." };
    for (const text of ["0.004", "22.505", "1e3", "0x10", "12 50", "-5"]) expect(parseUnit(text)).toEqual(cents);
    expect(parseUnit("22.5")).toEqual({ value: 22.5 });
    expect(parseUnit("$22.50")).toEqual({ value: 22.5 });
    expect(parseUnit(".5")).toEqual({ value: 0.5 });
    expect(parseUnit("25.")).toEqual({ value: 25 });
    expect(confirmBody({ state: "unknown", books: [], teams: ["team_a"], unit: "0.004" }, PROFILE)).toEqual(cents);
  });

  it("accepts commas only as thousands separators", () => {
    const cents = { error: "Enter an amount in dollars and cents, like 25 or 22.50." };
    for (const text of ["1,2,3", "12,50", "1,25", ",250", "1,250,", "1,,250", "22$", "1,2500"]) expect(parseUnit(text)).toEqual(cents);
    expect(parseUnit("1,000,000")).toEqual({ value: 1_000_000 });
    expect(parseUnit("$1,250.50")).toEqual({ value: 1250.5 });
    expect(parseUnit("$ 25")).toEqual({ value: 25 });
  });
});

describe("saveLabel", () => {
  it("names Today only while the today flag is on", () => {
    expect(saveLabel({ onboarding: true, profile_settings: true, today: true })).toBe("Save and go to Today");
    expect(saveLabel({ onboarding: true, profile_settings: true })).toBe(COPY.saveOnly);
    expect(saveLabel({ onboarding: true, profile_settings: true, today: false })).toBe("Save");
  });
});

describe("the words", () => {
  it("says where the stake came from", () => {
    expect(unitSource(UNIT, "bets")).toBe("From your last 10 bets, placed between Feb 21 and Mar 12.");
    expect(unitSource({ ...UNIT, sample_size: 1, bets_to: UNIT.bets_from }, "bets")).toBe("From your last 1 bet, placed on Feb 21.");
    expect(unitSource({ ...UNIT, sample_size: 1, bets_from: null, bets_to: null }, "slip")).toBe("From 1 bet slip.");
    expect(unitSource({ ...UNIT, amount: null, reason: "no_stakes", sample_size: 0 }, "slip")).toBe("The slip shows no stake, so no stake is suggested.");
  });

  it("says what Save stores: what is shown ticked or filled in, and an empty stake clears a saved one", () => {
    expect(COPY.reviewIntro).toBe("Untick anything you do not want. Only what is shown ticked or filled in here is saved.");
    expect(COPY.unitEmpty).toBe("Leave it empty to save no usual stake. An empty field clears one already saved.");
  });

  it("counts what is already saved and what was not listed", () => {
    expect(booksHeldNote(0)).toBeNull();
    expect(booksHeldNote(2)).toBe("2 of your books are already saved.");
    expect(teamsWatchedNote(1)).toBe("1 team from your bets is already followed.");
    expect(moreNote(14, "team", "teams")).toBe("Also in your bets: 14 more teams.");
    expect(moreNote(0, "team", "teams")).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import {
  answerSummary,
  combinedReasonText,
  costText,
  draftReady,
  fairCaption,
  ignoredLines,
  legGame,
  legTitle,
  missingForLog,
  placedAtFromInput,
  slipRequest,
  type CheckedLeg,
  type SlipCheck,
} from "./check-slip";
import { APP_NAV, flagsForPath } from "./site";

const PRICE = { american: -110, decimal: 1.909091, implied_probability: 0.52381 };

function leg(overrides: Partial<CheckedLeg> = {}): CheckedLeg {
  return {
    position: 0,
    text: "Port Sable Lanterns +5.5 -110 vs Emberton Cinders",
    status: "priced",
    reason: null,
    reason_text: null,
    match: {
      event_id: "evt_1",
      league: "nba",
      event_label: "Emberton Cinders at Port Sable Lanterns",
      start_time: "2026-03-15T00:00:00Z",
      market: "spread",
      outcome_key: "home",
      line: 5.5,
      selection: "Port Sable Lanterns +5.5",
    },
    offered: PRICE,
    fair: { probability: 0.5, books_used: 4, price: { american: 100, decimal: 2, implied_probability: 0.5 } },
    best_overall: null,
    best_at_your_books: null,
    cost_per_100: 4.55,
    as_of: "2026-03-14T19:30:00Z",
    ...overrides,
  } as CheckedLeg;
}

function answer(overrides: Partial<SlipCheck> = {}): SlipCheck {
  return {
    data_mode: "synthetic",
    source: "text",
    pricing: "current",
    priced_as_of: "2026-03-14T19:30:00Z",
    books: [],
    books_source: "none",
    legs: [leg(), leg({ position: 1, status: "cannot_price", reason: "same_game", reason_text: "Same game.", fair: null, cost_per_100: null })],
    ignored_lines: [],
    log_draft: null,
    log_draft_missing: ["stake", "sportsbook"],
    method: "m",
    caveat: "c",
    ...overrides,
  } as SlipCheck;
}

describe("check my bet", () => {
  it("names a leg by its match, and by its text when unmatched", () => {
    expect(legTitle(leg())).toBe("Port Sable Lanterns +5.5");
    expect(legGame(leg())).toBe("Emberton Cinders at Port Sable Lanterns");
    expect(legTitle(leg({ match: null }))).toBe("Port Sable Lanterns +5.5 -110 vs Emberton Cinders");
    expect(legGame(leg({ match: null }))).toBeNull();
  });

  it("puts the books used and the time beside the fair price", () => {
    expect(fairCaption(leg(), "UTC")).toBe("Mean of 4 sportsbooks, as of Mar 14, 7:30 PM UTC");
    expect(fairCaption(leg({ captured_at: "2026-03-14T19:01:40Z" }), "UTC")).toBe("Mean of 4 sportsbooks, as of Mar 14, 7:01 PM UTC");
    expect(fairCaption(leg({ fair: null }))).toBeNull();
  });

  it("shows the API's cost as it is, signed", () => {
    expect(costText(4.55)).toBe("+$4.55 per $100 against the fair price");
    expect(costText(-2)).toBe("−$2.00 per $100 against the fair price");
    expect(costText(null)).toBeNull();
  });

  it("says what a slip needs before it can be logged", () => {
    expect(missingForLog(answer())).toEqual(["the stake", "the sportsbook"]);
    expect(draftReady(answer())).toBe(false);
    const draft = { bet_type: "straight", legs: [], odds_format: "american" } as unknown as SlipCheck["log_draft"];
    expect(draftReady(answer({ log_draft: draft, log_draft_missing: [] }))).toBe(true);
    expect(draftReady(answer({ log_draft: draft, log_draft_missing: ["stake"] }))).toBe(false);
  });

  it("says when the slip lists legs that were not all read", () => {
    expect(missingForLog(answer({ log_draft_missing: ["all_legs", "stake"] }))).toEqual(["every leg it lists, one per line", "the stake"]);
  });

  it("shows the API's reason for no combined price, and nothing when there is one", () => {
    const text = "The slip shows a different number of legs than OddVex read, so it does not combine them.";
    const refused = { status: "cannot_price", reason: "legs_differ", reason_text: text, legs_counted: 2 } as SlipCheck["combined"];
    expect(combinedReasonText(answer({ combined: refused }))).toBe(text);
    const priced = { status: "priced", reason: null, reason_text: null, legs_counted: 2 } as SlipCheck["combined"];
    expect(combinedReasonText(answer({ combined: priced }))).toBeNull();
    expect(combinedReasonText(answer({ combined: null }))).toBeNull();
  });

  it("lists the lines not read as legs", () => {
    expect(ignoredLines(answer())).toEqual([]);
    expect(ignoredLines(answer({ ignored_lines: ["Parlay (2 legs)", "To win $62.50"] }))).toEqual(["Parlay (2 legs)", "To win $62.50"]);
  });

  it("sends placed_at only when a time is given", () => {
    expect(placedAtFromInput("")).toBeNull();
    expect(placedAtFromInput("not a time")).toBeNull();
    expect(placedAtFromInput("2026-03-14T14:00")).toMatch(/^2026-03-1\dT\d\d:00:00\.000Z$/);
    expect(slipRequest("a", null)).toEqual({ text: "a" });
    expect(slipRequest("a", "2026-03-14T19:00:00.000Z")).toEqual({ text: "a", placed_at: "2026-03-14T19:00:00.000Z" });
  });

  it("summarises the answer in words", () => {
    expect(answerSummary(answer())).toBe("2 legs: 1 priced, 1 cannot be priced.");
  });

  it("is behind its flag in the navigation and the proxy", () => {
    expect(APP_NAV.find((item) => item.href === "/app/check")?.flag).toBe("check_my_bet");
    expect(flagsForPath("/app/check")).toEqual(["check_my_bet"]);
  });
});

import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { carriesDollars, consensusTime, DOLLAR_REQUESTS, dollarLines, dollarViewOf, isDollarRequest, withDollarView, type Dollars } from "./dollar-view";

type Operation = { operationId?: string; parameters?: { name: string; in: string }[] };
const DOCUMENT = path.resolve(__dirname, "../../../../services/api/openapi.json");
const openapi = JSON.parse(readFileSync(DOCUMENT, "utf8")) as { paths: Record<string, Record<string, Operation>> };

/** Every operation of the published schema as (method, sample path, operation id, takes dollar_view). */
function operations(): { method: string; sample: string; id: string; dollars: boolean }[] {
  const found = [];
  for (const [template, item] of Object.entries(openapi.paths)) {
    for (const [method, operation] of Object.entries(item)) {
      if (typeof operation !== "object" || !operation.operationId) continue;
      found.push({
        method: method.toUpperCase(),
        sample: template.replace(/\{[^}]+\}/g, "abc123"),
        id: operation.operationId,
        dollars: (operation.parameters ?? []).some((p) => p.in === "query" && p.name === "dollar_view"),
      });
    }
  }
  return found;
}

const BASE: Dollars = {
  risked: 100,
  won: 90.91,
  fair_won: 95.74,
  cost: 2.47,
  fair_probability: 0.51087,
  fair_books: 2,
  fair_basis: "consensus",
  fair_as_of: "2026-03-14T23:30:00Z",
  cannot_price: null,
};

describe("the allowlist", () => {
  it("is exactly the operations that declare dollar_view in services/api/openapi.json", () => {
    const all = operations();
    const declared = all.filter((op) => op.dollars);
    expect(declared).toHaveLength(18);
    expect(new Set(DOLLAR_REQUESTS.map((entry) => entry.operation))).toEqual(new Set(declared.map((op) => op.id)));
    for (const op of all) expect(isDollarRequest(op.method, op.sample), `${op.method} ${op.sample}`).toBe(op.dollars);
  });

  it("never matches the summary, the analytics, line history or the profile", () => {
    for (const path of ["/v1/bets/summary", "/v1/bets/analytics", "/v1/events/x/line-history", "/v1/me/profile", "/v1/flags", "/v1/me"]) {
      expect(isDollarRequest("GET", path), path).toBe(false);
    }
    expect(isDollarRequest("GET", "/v1/value?league=nba")).toBe(true);
  });

  it("adds the parameter to a URL with or without a query", () => {
    expect(withDollarView("/v1/value")).toBe("/v1/value?dollar_view=true");
    expect(withDollarView("/v1/value?league=nba")).toBe("/v1/value?league=nba&dollar_view=true");
  });

  it("is on only for a document that holds true", () => {
    expect(dollarViewOf(null)).toBe(false);
    expect(dollarViewOf({ dollar_view: false } as never)).toBe(false);
    expect(dollarViewOf({} as never)).toBe(false);
    expect(dollarViewOf({ dollar_view: true } as never)).toBe(true);
  });
});

describe("the words around the server's amounts", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("prints the server's numbers and labels the consensus estimate with its time in ET", () => {
    vi.useFakeTimers({ now: new Date("2026-03-14T20:00:00Z") });
    expect(dollarLines(BASE)).toEqual({
      riskWin: "Risk $100.00 · win $90.91",
      cost: "Expected cost $2.47 per $100",
      basis: "Fair price: consensus estimate of 2 books, as of 7:30 PM ET",
    });
    expect(consensusTime("2026-01-14T23:30:00Z", new Date("2026-01-14T23:45:00Z"))).toBe("6:30 PM ET");
  });

  it("dates a consensus estimate that is not from today in ET, with the year when it is not this year", () => {
    // 23:30 UTC on 14 January is 6:30 PM ET that day; 05:00 UTC on the 15th is 12:00 AM on the 15th in ET, so the
    // estimate is from yesterday.
    expect(consensusTime("2026-01-14T23:30:00Z", new Date("2026-01-15T05:00:00Z"))).toBe("Jan 14, 6:30 PM ET");
    // 02:00 UTC on the 15th is still the 14th in ET: today, no date.
    expect(consensusTime("2026-01-14T23:30:00Z", new Date("2026-01-15T02:00:00Z"))).toBe("6:30 PM ET");
    expect(consensusTime("2025-12-31T23:30:00Z", new Date("2026-01-14T15:00:00Z"))).toBe("Dec 31, 2025, 6:30 PM ET");
    vi.useFakeTimers({ now: new Date("2026-03-15T14:00:00Z") });
    expect(dollarLines(BASE).basis).toBe("Fair price: consensus estimate of 2 books, as of Mar 14, 7:30 PM ET");
  });

  it("prints no consensus line for a consensus of no books, only why the cost cannot be priced", () => {
    const none = dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, fair_books: 0, cannot_price: "thin_consensus" });
    expect(none.basis).toBeNull();
    expect(none.cost).toBe("Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.");
  });

  it("drops only the sign for a price that pays more than fair", () => {
    expect(dollarLines({ ...BASE, won: 105, cost: -2.5 }).cost).toBe("Pays $2.50 more than the consensus estimate per $100");
    expect(dollarLines({ ...BASE, fair_basis: "entered_prices", fair_books: null, fair_as_of: null, cost: -1.86 })).toEqual({
      riskWin: "Risk $100.00 · win $90.91",
      cost: "Pays $1.86 more than the no-vig price per $100",
      basis: "No-vig estimate from the prices you entered",
    });
  });

  it("says plainly when the cost cannot be priced", () => {
    const thin = dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, fair_books: 1, cannot_price: "thin_consensus" });
    expect(thin.cost).toBe("Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.");
    // A consensus of 1 book is not labelled as the fair price the server refused to price against.
    expect(thin.basis).toBeNull();
    // A quote outside the comparison still has a consensus of 2 books beside it.
    expect(dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, cannot_price: "not_compared" }).basis).toMatch(/^Fair price: consensus estimate of 2 books/);
    // A placement-time consensus can exist (the snapshot archive's as-of read); Dollar View does not use it (OQ-75).
    expect(dollarLines({ ...BASE, fair_basis: null, fair_books: null, fair_as_of: null, cost: null, cannot_price: "not_kept" }).cost).toBe(
      "Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.",
    );
    expect(dollarLines({ ...BASE, won: null, cost: null, cannot_price: "price_out_of_range" }).riskWin).toBe("Risk $100.00");
  });

  it("does not claim exactly no cost for an amount under half a cent", () => {
    expect(dollarLines({ ...BASE, cost: 0 }).cost).toBe("Expected cost under 1 cent per $100 against the consensus estimate");
  });

  it("does not print a cost for the fair price itself", () => {
    expect(dollarLines({ ...BASE, won: 95.74, cost: 0 }, { fairPrice: true }).cost).toBeNull();
  });

  it("finds a restatement anywhere in an answer", () => {
    expect(carriesDollars([{ price: {} }])).toBe(false);
    expect(carriesDollars({ books: [{ outcomes: [{ dollars: null }] }] })).toBe(false);
    expect(carriesDollars({ books: [{ outcomes: [{ dollars: BASE }] }] })).toBe(true);
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { CLEAR_MODE_NOTE, rowSummary, showClearModeSwitch, type RowParts } from "@/lib/clear-mode";

const P110 = { american: -110, decimal: 1.909, implied_probability: 0.5238 };
const P100 = { american: 100, decimal: 2.0, implied_probability: 0.5 };

const BOOK: RowParts = {
  kind: "book",
  book: "Northline",
  status: "open",
  stale: false,
  outcomes: [
    { name: "Copper Ridge Kestrels", line: null, price: P110, best: true },
    { name: "Harbor City Hawks", line: null, price: P100, best: false },
  ],
};

describe("rowSummary", () => {
  afterEach(() => vi.useRealTimers());

  it("says a book row's prices, which one is best, and that it is stale", () => {
    expect(rowSummary(BOOK, "american")).toBe("Northline: Copper Ridge Kestrels −110, best price; Harbor City Hawks +100.");
    expect(rowSummary({ ...BOOK, stale: true }, "decimal")).toBe("Northline: Copper Ridge Kestrels 1.91, best price; Harbor City Hawks 2.00; stale.");
    expect(rowSummary(BOOK, "implied_probability")).toBe("Northline: Copper Ridge Kestrels 52.4%, best price; Harbor City Hawks 50.0%.");
    expect(rowSummary({ ...BOOK, status: "suspended" }, "american")).toBe("Northline: suspended.");
  });

  it("includes the line the page shows for spreads and totals", () => {
    const spread: RowParts = { ...BOOK, outcomes: [{ name: "Copper Ridge Kestrels", line: "−3.5", price: P110, best: false }] };
    expect(rowSummary(spread, "american")).toBe("Northline: Copper Ridge Kestrels −3.5 −110.");
  });

  it("says a board card's best price and book for each outcome", () => {
    const card: RowParts = {
      kind: "board",
      event: "Harbor City Hawks at Copper Ridge Kestrels",
      outcomes: [
        { name: "Harbor City Hawks", line: null, price: P100, book: "Summit" },
        { name: "Copper Ridge Kestrels", line: null, price: P110, book: "Northline" },
      ],
    };
    expect(rowSummary(card, "american")).toBe(
      "Harbor City Hawks at Copper Ridge Kestrels: Harbor City Hawks best price +100 at Summit; Copper Ridge Kestrels best price −110 at Northline.",
    );
  });

  it("says a value row's outcome, best price, book and signed edge", () => {
    const row: RowParts = { kind: "value", event: "Hawks at Kestrels", outcome: "Over", line: "221.5", book: "Kestrel", price: P100, edge: 0.0213 };
    expect(rowSummary(row, "american")).toBe("Hawks at Kestrels: Over 221.5, best price +100 at Kestrel, edge +2.13%.");
    expect(rowSummary({ ...row, edge: -0.004 }, "decimal")).toBe("Hawks at Kestrels: Over 221.5, best price 2.00 at Kestrel, edge −0.40%.");
  });

  it("is identical for the same API fields at two different clock times (no client-time text)", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-03-14T19:30:00Z"));
    const first = [rowSummary(BOOK, "american"), rowSummary({ ...BOOK, stale: true }, "decimal")];
    vi.setSystemTime(new Date("2026-03-14T23:59:59Z"));
    expect([rowSummary(BOOK, "american"), rowSummary({ ...BOOK, stale: true }, "decimal")]).toEqual(first);
  });
});

describe("showClearModeSwitch", () => {
  it("offers turning Clear Mode on only when the page offers it", () => {
    expect(showClearModeSwitch(true, "standard")).toBe(true);
    expect(showClearModeSwitch(false, "standard")).toBe(false);
    expect(showClearModeSwitch(false, undefined)).toBe(false);
  });

  it("always shows the switch while the profile is in Clear Mode, so it can be left when the entitlements fail", () => {
    // The settings page answers `false` when GET /v1/me/entitlements failed (mayUse(null) is false).
    expect(showClearModeSwitch(false, "clear")).toBe(true);
    expect(showClearModeSwitch(true, "clear")).toBe(true);
  });
});

describe("CLEAR_MODE_NOTE", () => {
  it("names the screens that speak updates instead of promising them everywhere", () => {
    expect(CLEAR_MODE_NOTE).toContain("focused row on the odds, game and value screens");
    expect(CLEAR_MODE_NOTE).not.toContain("the row you are on");
  });
});

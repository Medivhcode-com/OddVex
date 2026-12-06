import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { breakdownUnavailableText, intervalText, leakPath, overpaidText, reasonLabel } from "./leak";

type Property = { enum?: string[]; anyOf?: Property[] };
const DOCUMENT = path.resolve(__dirname, "../../../../services/api/openapi.json");
const openapi = JSON.parse(readFileSync(DOCUMENT, "utf8")) as {
  components: { schemas: Record<string, { properties: Record<string, Property> }> };
};

/** Every value the API may send in a per-bet reason field (from the OpenAPI document). */
function apiReasons(field: "cost_reason" | "clv_reason"): string[] {
  const property = openapi.components.schemas.LeakBetOut.properties[field];
  return [property, ...(property.anyOf ?? [])].flatMap((item) => item.enum ?? []);
}

describe("leakPath", () => {
  it("names the week only when one is given", () => {
    expect(leakPath("headline")).toBe("/v1/leak-report");
    expect(leakPath("breakdown", "2026-W11")).toBe("/v1/leak-report/breakdown?week=2026-W11");
  });
});

describe("reasonLabel", () => {
  it("takes the gap from the answer", () => {
    expect(reasonLabel("archive_gap", 840)).toBe("No capture within 14 minutes before it was placed");
    expect(reasonLabel("archive_gap", 600)).toBe("No capture within 10 minutes before it was placed");
    expect(reasonLabel("close_not_captured", 840)).toBe("No pregame capture within 14 minutes before the start");
  });
  it("does not say no capture was taken before the start when the game's status lagged past it", () => {
    // start_time_passed_upcoming: the game was still captured as not started after its start
    // time; a capture minutes before the start may exist, so the label must not deny it.
    const label = reasonLabel("start_time_passed_upcoming", 840);
    expect(label).toBe("The game still showed as not started after its start time, so its close cannot be confirmed");
    expect(label).not.toMatch(/No capture|No pregame capture/);
    expect(apiReasons("clv_reason")).toContain("start_time_passed_upcoming");
  });
  it("has its own words for every reason the API can send", () => {
    const reasons = new Set([...apiReasons("cost_reason"), ...apiReasons("clv_reason")]);
    expect(reasons.size).toBeGreaterThanOrEqual(18);
    for (const reason of reasons) {
      // Not the fallback (the code with spaces): each reason has a written label.
      expect([reason, reasonLabel(reason)]).not.toEqual([reason, reason.replaceAll("_", " ")]);
    }
  });
  it("is true for a single futures bet, not only for parlays", () => {
    // The API gives not_a_single for every bet that is not a straight bet with one leg,
    // a one-leg futures bet included.
    const label = reasonLabel("not_a_single");
    expect(label).toBe("Not a straight bet with one leg (parlays, same-game parlays and futures are not priced)");
    expect(label).not.toMatch(/multi-leg|priced only as/);
  });
  it("says a bet waits rather than giving a price for a time the archive has not settled", () => {
    expect(reasonLabel("placed_in_future")).toBe("Its placement time is later than now, so it is not priced yet");
    // After the next capture the bet can still have another reason (archive_gap, ...).
    expect(reasonLabel("awaiting_capture")).toBe("Placed after the latest price capture: not priced until the next capture is in");
    expect(reasonLabel("start_not_seen")).toMatch(/not seen starting/);
  });
});

describe("intervalText", () => {
  it("shows the API's bounds", () => {
    expect(intervalText(0.01, 0.05, null, 10)).toBe("95% interval 1.0% to 5.0%");
  });
  it("says why there is no interval", () => {
    expect(intervalText(null, null, "too_few_bets", 10)).toBe("Not enough bets for an interval (needs 10)");
    // The same rate as the API says: for the cost share, every bet at the same share of its
    // stake (typically all at the best price), not the same win or loss.
    expect(intervalText(null, null, "no_variation", 10)).toBe("No interval: every bet had the same rate");
  });
});

describe("overpaidText", () => {
  it("gives the API's dollars when a bet was priced", () => {
    expect(overpaidText(1.49, 5)).toBe("$1.49");
    expect(overpaidText(0, 3)).toBe("$0.00");
  });
  it("gives no dollar figure when no bet was priced or the API gave none", () => {
    expect(overpaidText(0, 0)).toBe("n/a");
    expect(overpaidText(null, null)).toBe("n/a");
    expect(overpaidText(undefined, 4)).toBe("n/a");
  });
});

describe("breakdownUnavailableText", () => {
  it("says why the breakdown is missing instead of dropping it", () => {
    expect(breakdownUnavailableText(429)).toMatch(/^Too many Leak Reports/);
    expect(breakdownUnavailableText(503)).toMatch(/being tidied/);
    expect(breakdownUnavailableText(403)).toMatch(/plan does not include/);
    expect(breakdownUnavailableText(null)).toMatch(/could not be loaded/);
  });
});

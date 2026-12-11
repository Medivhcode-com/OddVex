import { describe, expect, it } from "vitest";
import { analyzerQuery, TREND_VERDICT_SUMMARY, trendStressText, type TrendStress } from "./trend-stress";

/** The API's member for the NHL example of the design note (window 5, both flags fire). */
const FRAGILE: TrendStress = {
  as_of: "2026-03-14T19:30:00Z",
  verdict: "fragile_both",
  recent: { over_count: 2, sample_size: 5, rate: 0.4 },
  baseline: { over_count: 17, sample_size: 40, rate: 0.425, ci_low: 0.2851, ci_high: 0.5781 },
  shared_games: 5,
  same_games: false,
  material_change: 0.1,
  leave_one_out: { flag: true, rate_low: 0.25, rate_high: 0.5, baseline_rate_low: 0.4103, baseline_rate_high: 0.4359 },
  overtime: {
    reported: true,
    unknown_games: 0,
    recent_games: 1,
    baseline_games: 6,
    recent: { over_count: 1, sample_size: 4, rate: 0.25 },
    baseline: { over_count: 15, sample_size: 34, rate: 0.4412 },
    flag: true,
  },
};

const NO_GAMES: TrendStress = {
  as_of: "2026-03-14T19:30:00Z",
  verdict: "no_games",
  recent: { over_count: 0, sample_size: 0, rate: null },
  baseline: { over_count: 0, sample_size: 0, rate: null, ci_low: null, ci_high: null },
  shared_games: 0,
  same_games: true,
  material_change: 0.1,
  leave_one_out: { flag: null, rate_low: null, rate_high: null, baseline_rate_low: null, baseline_rate_high: null },
  overtime: {
    reported: true,
    unknown_games: 0,
    recent_games: 0,
    baseline_games: 0,
    recent: { over_count: 0, sample_size: 0, rate: null },
    baseline: { over_count: 0, sample_size: 0, rate: null },
    flag: null,
  },
};

describe("analyzerQuery", () => {
  const filters = { market: "points", window: "10", split: "all" };
  it("is the query sent before this feature while the flag is off or missing", () => {
    expect(analyzerQuery(filters, {})).toEqual({ market: "points", window: "10", split: "all" });
    expect(analyzerQuery(filters, { trend_stress: false })).toEqual({ market: "points", window: "10", split: "all" });
    expect("trend_stress" in analyzerQuery(filters, { trend_stress: false })).toBe(false);
  });
  it("asks for the member only while the flag is on", () => {
    expect(analyzerQuery(filters, { trend_stress: true })).toEqual({ market: "points", window: "10", split: "all", trend_stress: "true" });
  });
});

describe("trendStressText", () => {
  it("maps every verdict the API can send to a fixed summary", () => {
    for (const verdict of Object.keys(TREND_VERDICT_SUMMARY) as TrendStress["verdict"][]) {
      expect(trendStressText({ ...FRAGILE, verdict }, "x")?.summary).toBe(TREND_VERDICT_SUMMARY[verdict]);
    }
    expect(TREND_VERDICT_SUMMARY.fragile_both).toBe("Fragile: dropping one game or leaving out overtime games changes this");
    expect(TREND_VERDICT_SUMMARY.holds).toBe("Holds up: no single game or overtime changes this");
  });

  it("renders nothing for a verdict it does not know", () => {
    expect(trendStressText({ ...FRAGILE, verdict: "lock" as TrendStress["verdict"] }, "x")).toBeNull();
    expect(trendStressText({ ...FRAGILE, verdict: "toString" as TrendStress["verdict"] }, "x")).toBeNull();
  });

  it("says the samples, the shared games, both leave-one-out ranges and the overtime recount as served", () => {
    const text = trendStressText(FRAGILE, "Mar 14, 3:30 PM EDT")!;
    expect(text.rows).toEqual([
      { label: "Recent", over: 2, games: 5, rate: "40.0%" },
      { label: "All logged games", over: 17, games: 40, rate: "42.5%" },
      { label: "Recent without overtime games", over: 1, games: 4, rate: "25.0%" },
      { label: "All logged games without overtime games", over: 15, games: 34, rate: "44.1%" },
    ]);
    expect(text.lines).toEqual([
      "Recent: 2 of 5 over (40.0%). All logged games: 17 of 40 (42.5%, 95% range 28.5% to 57.8%). 5 games are in both.",
      "With any one of the 5 recent games dropped (one game fewer), the recent rate is 25.0% to 50.0%. With any one of all 40 logged games dropped, the rate of all logged games is 41.0% to 43.6%.",
      "Without 1 overtime game, recent: 1 of 4 (25.0%). Without 6 overtime games, all logged games: 15 of 34 (44.1%).",
    ]);
    expect(text.footer).toBe("As of Mar 14, 3:30 PM EDT. Past games only; this is not a prediction.");
  });

  it("says the threshold in percentage points", () => {
    expect(trendStressText(FRAGILE, "x")!.rule).toBe(
      "A change counts when the recent rate moves 10 percentage points or more, or no longer sits on the same side of the rate of all logged games.",
    );
  });

  it("says when overtime is not reported, and shows no recount", () => {
    const text = trendStressText(
      {
        ...FRAGILE,
        verdict: "holds_ot_unknown",
        overtime: { reported: false, unknown_games: 40, recent_games: null, baseline_games: null, recent: null, baseline: null, flag: null },
      },
      "x",
    )!;
    expect(text.rows).toHaveLength(2);
    expect(text.lines).toContain("Overtime is not reported for 40 of these games, so this check cannot be made.");
    expect(text.summary).toBe("No single game changes this; overtime cannot be checked");
  });

  it("handles one game, the same games and no games without inventing numbers", () => {
    const one = trendStressText(
      { ...FRAGILE, recent: { over_count: 1, sample_size: 1, rate: 1 }, leave_one_out: { ...FRAGILE.leave_one_out, rate_low: null, rate_high: null } },
      "x",
    )!;
    expect(one.lines).toContain("Only one game is counted; dropping it leaves nothing to compare.");
    const empty = trendStressText(NO_GAMES, "x")!;
    expect(empty.summary).toBe("Not enough games to test");
    expect(empty.lines[0]).toBe("Recent: 0 of 0 over (n/a). All logged games: 0 of 0 (n/a). 0 games are in both.");
    expect(empty.lines).toContain("Recent window and all logged games are the same games.");
    expect(empty.lines.some((line) => line.includes("dropped"))).toBe(false);
  });
});

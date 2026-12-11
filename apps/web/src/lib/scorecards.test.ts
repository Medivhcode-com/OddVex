import { describe, expect, it } from "vitest";
import {
  beatCloseText,
  binLabel,
  closingReasonText,
  cursorParam,
  figureDetail,
  figureValue,
  formatScorecardTime,
  isWithheld,
  pickSeries,
  PLAN_REQUIRED_TEXT,
  QUIET_TEXT,
  resultText,
  sampleText,
  seriesLabel,
  versionsText,
} from "./scorecards";

const NEED = { records: 30, games: 30 };
const shown = { sample_size: 33, games: 30, value: 0.0042, ci_low: -0.003, ci_high: 0.0114 };
const withheld = { sample_size: 12, games: 9, value: null, ci_low: null, ci_high: null };

describe("formatScorecardTime", () => {
  it("includes the year, so a record's time is never ambiguous between years", () => {
    const text = formatScorecardTime("2026-11-15T18:00:00Z");
    expect(text).toContain("Nov 15");
    expect(text).toContain("2026");
    expect(text).toMatch(/1:00\sPM/);
    expect(text).toContain("EST");
    expect(formatScorecardTime("2027-11-15T18:00:00Z")).toContain("2027");
  });
});

describe("figures", () => {
  it("shows a value with its sample size in records and games and its interval", () => {
    expect(figureValue(shown, "signed")).toBe("+0.42%");
    expect(figureDetail(shown, "signed", NEED)).toBe("n = 33 in 30 games; 95% interval −0.30% to +1.14%");
    expect(isWithheld(shown)).toBe(false);
  });

  it("says why a figure is withheld and what it needs", () => {
    expect(figureValue(withheld, "signed")).toBe("Not enough data");
    expect(figureDetail(withheld, "rate", NEED)).toBe("n = 12 in 9 games; 30 records in 30 games needed");
    expect(isWithheld(withheld)).toBe(true);
  });

  it("formats a rate without a sign", () => {
    const rate = { sample_size: 30, games: 30, value: 0.6, ci_low: 0.423201, ci_high: 0.754096 };
    expect(figureValue(rate, "rate", 1)).toBe("60.0%");
    expect(figureDetail(rate, "rate", NEED, 0.95, 1)).toBe("n = 30 in 30 games; 95% interval 42.3% to 75.4%");
  });

  it("counts one game in the singular", () => {
    expect(sampleText(1, 1)).toBe("n = 1 in 1 game");
  });
});

describe("words for a record", () => {
  it("names every closing reason, the comparison and the result in words", () => {
    expect(closingReasonText("no_closing_capture")).toBe("No capture close enough to the start");
    expect(closingReasonText("line_not_quoted_at_close")).toBe("The line was not quoted at the close");
    expect(closingReasonText("too_few_books_at_close")).toBe("Fewer than 2 books quoted it at the close");
    expect(closingReasonText(null)).toBe("");
    expect(closingReasonText("something_new")).toBe("No closing line");
    expect([beatCloseText(true), beatCloseText(false), beatCloseText(null)]).toEqual(["Yes", "No", "Not compared"]);
    expect([resultText("won"), resultText("lost"), resultText("push"), resultText(null)]).toEqual(["Won", "Lost", "Push", "No result"]);
  });

  it("labels a calibration bin", () => {
    expect(binLabel(0.4, 0.6)).toBe("40% to 60%");
  });
});

describe("series", () => {
  const list = [
    { id: 1, current: false },
    { id: 4, current: true },
    { id: 7, current: false },
  ];

  it("picks the requested series, else the current one, else the newest", () => {
    expect(pickSeries(list, "7")?.id).toBe(7);
    expect(pickSeries(list, undefined)?.id).toBe(4);
    expect(pickSeries(list, "99")?.id).toBe(4);
    expect(pickSeries(list, "x")?.id).toBe(4);
    expect(pickSeries([{ id: 2, current: false }, { id: 3, current: false }], undefined)?.id).toBe(3);
    expect(pickSeries([], undefined)).toBeUndefined();
  });

  it("labels a series and its versions", () => {
    expect(seriesLabel({ id: 4, current: true })).toBe("Series 4 (current)");
    expect(seriesLabel({ id: 1, current: false })).toBe("Series 1 (closed)");
    expect(versionsText({ signal_method: "value.best_vs_consensus", signal_version: 1, scoring_method: "scorecard.value_flag", scoring_version: 1, rules_version: 1 })).toBe(
      "value.best_vs_consensus version 1, scorecard.value_flag version 1, builder rules version 1",
    );
  });

  it("reads a record cursor only when it is a positive whole number", () => {
    expect(cursorParam("12")).toBe(12);
    for (const bad of [undefined, "0", "-3", "1.5", "abc", "1e3", "12345678901234567890"]) expect(cursorParam(bad), String(bad)).toBeUndefined();
  });
});

describe("wording", () => {
  const BANNED = [/guarantee/i, /\blocks?\b/i, /risk[- ]free/i, /sure thing/i, /can[’']t lose/i, /win either way/i, /!/];
  it("is plain", () => {
    for (const text of [PLAN_REQUIRED_TEXT, QUIET_TEXT, figureDetail(withheld, "signed", NEED)]) {
      for (const banned of BANNED) expect(text, String(banned)).not.toMatch(banned);
    }
  });
});

import { describe, expect, it } from "vitest";
import { formatDateTime, formatStreak, shareOf, typographicMinus, formatSignedPercent, formatAge, formatAmerican, formatDecimal, formatLine, formatMoney, formatPercent, formatPoints, formatPrice, priceNote, titleCase } from "./format";

describe("formatAmerican", () => {
  it("signs positive prices and uses a true minus for negatives", () => {
    expect(formatAmerican(142)).toBe("+142");
    expect(formatAmerican(-165)).toBe("−165");
    expect(formatAmerican(100)).toBe("+100");
  });
  it("rounds fractional American prices", () => {
    expect(formatAmerican(141.6)).toBe("+142");
  });
});

describe("formatPrice", () => {
  const price = { american: -110, decimal: 1.9090909, implied_probability: 0.5238 };
  it("follows the chosen format", () => {
    expect(formatPrice(price, "american")).toBe("−110");
    expect(formatPrice(price, "decimal")).toBe("1.91");
    expect(formatPrice(price, "implied_probability")).toBe("52.4%");
    expect(formatDecimal(2.5)).toBe("2.50");
  });
  it("prints the API's implied probability, never one worked out from the other fields", () => {
    // Deliberately inconsistent: 1 / 1.9091 would be 52.4%. A client that converted would print that.
    expect(formatPrice({ american: -110, decimal: 1.9091, implied_probability: 0.5 }, "implied_probability")).toBe("50.0%");
  });
});

describe("priceNote", () => {
  const price = { implied_probability: 0.5238 };
  it("shows the implied probability under an American or decimal price, and not again under an implied % price", () => {
    expect(priceNote(price, "american", false)).toBe("52.4%");
    expect(priceNote(price, "decimal", false)).toBe("52.4%");
    expect(priceNote(price, "implied_probability", false)).toBe("");
  });
  it("says Best for the best price in every format", () => {
    for (const format of ["american", "decimal", "implied_probability"] as const) expect(priceNote(price, format, true)).toBe("Best");
  });
});

describe("formatLine", () => {
  it("formats totals unsigned and spreads signed", () => {
    expect(formatLine(221.5)).toBe("221.5");
    expect(formatLine(-3.5, { signed: true })).toBe("−3.5");
    expect(formatLine(7, { signed: true })).toBe("+7");
    expect(formatLine(0, { signed: true })).toBe("PK");
  });
  it("returns an empty string when there is no line", () => {
    expect(formatLine(null)).toBe("");
    expect(formatLine(undefined)).toBe("");
  });
});

describe("formatPercent", () => {
  it("formats probabilities", () => {
    expect(formatPercent(0.4132)).toBe("41.3%");
    expect(formatPercent(0.5, 0)).toBe("50%");
  });
  it("does not invent a number for missing values", () => {
    expect(formatPercent(null)).toBe("n/a");
    expect(formatPercent(Number.NaN)).toBe("n/a");
  });
});

describe("negative and signed percentages", () => {
  it("uses a true minus and never prints negative zero", () => {
    expect(formatPercent(-0.333)).toBe("−33.3%");
    expect(formatPercent(-0.0001)).toBe("0.0%");
    expect(formatSignedPercent(0.125)).toBe("+12.5%");
    expect(formatSignedPercent(-0.02)).toBe("−2.0%");
    expect(formatSignedPercent(-0.0001)).toBe("0.0%");
    expect(formatSignedPercent(null)).toBe("n/a");
  });
});

describe("formatMoney", () => {
  it("formats amounts, with an explicit sign on request", () => {
    expect(formatMoney(1250)).toBe("$1,250.00");
    expect(formatMoney(-20.5)).toBe("−$20.50");
    expect(formatMoney(42, { signed: true })).toBe("+$42.00");
    expect(formatMoney(0, { signed: true })).toBe("$0.00");
  });
});

describe("formatAge", () => {
  const now = new Date("2026-11-15T12:00:00Z");
  it("picks a readable unit", () => {
    expect(formatAge("2026-11-15T11:59:18Z", now)).toBe("42s ago");
    expect(formatAge("2026-11-15T11:51:00Z", now)).toBe("9 min ago");
    expect(formatAge("2026-11-15T09:00:00Z", now)).toBe("3h ago");
    expect(formatAge("2026-11-10T12:00:00Z", now)).toBe("5d ago");
  });
  it("never reports a negative age for clock skew", () => {
    expect(formatAge("2026-11-15T12:00:05Z", now)).toBe("0s ago");
  });
});

describe("titleCase", () => {
  it("turns keys into labels", () => {
    expect(titleCase("passing_yards")).toBe("Passing Yards");
  });
});

describe("typographicMinus", () => {
  it("replaces a leading hyphen on figures with a true minus", () => {
    expect(typographicMinus("-199 to -110")).toBe("−199 to −110");
    expect(typographicMinus("Below -5%")).toBe("Below −5%");
    expect(typographicMinus("-200 or shorter")).toBe("−200 or shorter");
  });
  it("leaves ranges, words and positive figures alone", () => {
    expect(typographicMinus("$10 to $24.99")).toBe("$10 to $24.99");
    expect(typographicMinus("+101 to +200")).toBe("+101 to +200");
    expect(typographicMinus("Same-game parlay")).toBe("Same-game parlay");
    expect(typographicMinus("2026-09")).toBe("2026-09");
  });
});

describe("formatStreak", () => {
  it("describes a run without judging it", () => {
    expect(formatStreak("win", 3)).toBe("3 wins");
    expect(formatStreak("win", 1)).toBe("1 win");
    expect(formatStreak("loss", 1)).toBe("1 loss");
    expect(formatStreak("loss", 4)).toBe("4 losses");
  });
  it("says none when there is no run", () => {
    expect(formatStreak("none", 0)).toBe("None");
    expect(formatStreak("win", 0)).toBe("None");
    expect(formatStreak("something_new", 2)).toBe("None");
  });
});

describe("shareOf", () => {
  it("is a clamped share for bar widths", () => {
    expect(shareOf(3, 12)).toBe(0.25);
    expect(shareOf(0, 12)).toBe(0);
    expect(shareOf(20, 12)).toBe(1);
    expect(shareOf(-1, 12)).toBe(0);
  });
  it("is zero when there is nothing to divide by", () => {
    expect(shareOf(3, 0)).toBe(0);
    expect(shareOf(Number.NaN, 5)).toBe(0);
  });
});

describe("formatDateTime", () => {
  it("shows the day, the time and the zone", () => {
    expect(formatDateTime("2026-11-16T19:14:24Z")).toBe("Nov 16, 2:14 PM EST");
  });
});

describe("formatPoints", () => {
  it("prints a fraction as percentage points with no float noise", () => {
    expect(formatPoints(0.1)).toBe("10 percentage points");
    expect(formatPoints(0.25)).toBe("25 percentage points");
    expect(formatPoints(0.025)).toBe("2.5 percentage points");
    expect(formatPoints(0.01)).toBe("1 percentage point");
    expect(formatPoints(1 - 0.9)).toBe("10 percentage points");
  });
});

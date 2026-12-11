import { describe, expect, it } from "vitest";
import { base64Bytes, bookStatusText, dayStatusText, deviceTimeZone, dollars, encodedSize, importProblems, importTooLarge, limitedByText, lossCapLabel, recordsErrorText, REPORT_SLOW, REPORT_TIMEOUT_MS, reportFailureText, SPLIT_ADVICE } from "./records";

describe("records helpers", () => {
  it("adds a dollar sign and separators to the API's text, without arithmetic", () => {
    expect(dollars("1145.45")).toBe("$1,145.45");
    expect(dollars("-50.00")).toBe("−$50.00");
    expect(dollars("0.00")).toBe("$0.00");
    expect(dollars("1234567.89")).toBe("$1,234,567.89");
    expect(dollars(null)).toBe("—");
    expect(dollars("12.3")).toBe("12.3");
  });

  it("says every status in words, never by colour alone", () => {
    expect(dayStatusText("match")).toBe("Matches");
    expect(dayStatusText("not_covered")).toBe("No statement");
    expect(bookStatusText("total_matches")).toMatch(/Totals match/);
    expect(bookStatusText("no_statement")).toBe("No statement imported");
  });

  it("labels the loss cap with the rule's fraction as sent, not a fixed 90%", () => {
    expect(lossCapLabel("0.90")).toBe("Loss cap (0.90 × losses)");
    expect(lossCapLabel("0.85")).toBe("Loss cap (0.85 × losses)");
    expect(lossCapLabel(null)).toBe("Loss cap");
    expect(limitedByText("winnings")).toBe("Limited by your winnings");
    expect(limitedByText("losses")).toBe("Limited by the loss cap");
    expect(limitedByText(null)).toBeUndefined();
  });

  it("measures the encoded request, not the characters, against the body limit", () => {
    const limits = { csv_characters: 60_000, body_bytes: 65_536 };
    expect(importTooLarge({ csv: "a,b\n" }, limits)).toBeNull();
    // 59,000 characters, but each CRLF and quote is escaped in JSON: over 64 KiB.
    const csv = '2026-01-02,"1.00"\r\n'.repeat(3_100);
    expect(csv.length).toBeLessThan(60_000);
    expect(encodedSize({ csv })).toBeGreaterThan(65_536);
    expect(importTooLarge({ csv }, limits)).toBe(SPLIT_ADVICE);
    expect(importTooLarge({ csv: "x".repeat(60_001) }, limits)).toBe(SPLIT_ADVICE);
    // Non-ASCII text takes more than one byte a character.
    expect(encodedSize({ csv: "é" })).toBe(JSON.stringify({ csv: "" }).length + 2);
  });

  it("lists import problems with their line and column", () => {
    const details = { error_count: 2, errors: [{ row: 3, column: "Net", code: "amount_not_cents" }, { row: null, column: "Date", code: "header_missing" }] };
    expect(importProblems(details)).toEqual(["Line 3, Net: an amount has more than two decimal places.", "Date: a column is missing from the header row."]);
    expect(importProblems(null)).toEqual([]);
  });

  it("maps a 413 to the split advice and gives records_busy its own text", () => {
    expect(recordsErrorText(413, "payload_too_large", "Request body too large")).toBe(SPLIT_ADVICE);
    expect(recordsErrorText(429, "records_busy", "x")).toMatch(/Try again in a few seconds/);
    expect(recordsErrorText(403, "plan_required", "x")).toBe("Records and tax is included with Premium.");
    expect(recordsErrorText(409, "statement_overlaps", "Another statement already covers it.")).toBe("Another statement already covers it.");
  });

  it("keeps the page usable when the report is refused, slow or unreachable", () => {
    const named = (name: string, fields: Record<string, unknown> = {}) => Object.assign(new Error("message from the API"), { name, ...fields });
    expect(reportFailureText(named("ApiError", { status: 429, code: "records_busy" }))).toMatch(/Reload in a few seconds/);
    expect(reportFailureText(named("ApiError", { status: 422, code: "too_many_sportsbooks" }))).toBe("message from the API");
    // A wait that ran out: the fetch is aborted (ApiUnavailableError), or the body read is.
    expect(reportFailureText(named("ApiUnavailableError"))).toBe(REPORT_SLOW);
    expect(reportFailureText(named("TimeoutError"))).toBe(REPORT_SLOW);
    // A server error still goes to the error page, as does anything else.
    expect(reportFailureText(named("ApiError", { status: 500, code: "internal_error" }))).toBeNull();
    expect(reportFailureText(new TypeError("bug"))).toBeNull();
    expect(reportFailureText("not an error")).toBeNull();
    expect(REPORT_TIMEOUT_MS).toBeGreaterThan(8000);
  });

  it("decodes the export's base64 to the file's bytes", () => {
    const bytes = base64Bytes(btoa("%PDF-1.4\n"));
    expect(Array.from(bytes.slice(0, 4))).toEqual([0x25, 0x50, 0x44, 0x46]);
  });

  it("uses the device time zone only when the report offers it", () => {
    expect(deviceTimeZone("America/Chicago")).toBe("America/Chicago");
    expect(deviceTimeZone("Europe/Paris")).toBe("America/New_York");
    expect(deviceTimeZone(undefined)).toBe("America/New_York");
  });
});

import type { Schemas } from "@oddvex/types";

/**
 * The records pack page's pure helpers (F05). No arithmetic on amounts: the API sends every
 * amount as exact text with two places, and these only add a dollar sign and thousands
 * separators to that text. Pure, so they are unit-tested (`records.test.ts`).
 */

export type TaxYearReport = Schemas["TaxYearReportOut"];
export type RecordsOverview = Schemas["RecordsOverviewOut"];
export type StatementOut = Schemas["StatementOut"];
export type TimeZone = Schemas["RecordsOverviewOut"]["time_zone"];

export const DEFAULT_TIME_ZONE: TimeZone = "America/New_York";

export const TIME_ZONE_LABELS: Record<TimeZone, string> = {
  "America/New_York": "Eastern (New York)",
  "America/Chicago": "Central (Chicago)",
  "America/Denver": "Mountain (Denver)",
  "America/Phoenix": "Arizona (Phoenix)",
  "America/Los_Angeles": "Pacific (Los Angeles)",
  "America/Anchorage": "Alaska (Anchorage)",
  "Pacific/Honolulu": "Hawaii (Honolulu)",
  UTC: "UTC",
};

export function isTimeZone(value: unknown): value is TimeZone {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(TIME_ZONE_LABELS, value);
}

/**
 * "1145.45" as "$1,145.45" and "-50.00" as "−$50.00", working on the text only (a typographic
 * minus, so screen readers say "minus"). Anything that is not two-place decimal text is shown as it came.
 */
export function dollars(amount: string | null | undefined): string {
  if (amount === null || amount === undefined) return "—";
  const match = /^(-?)(\d+)\.(\d{2})$/.exec(amount);
  if (!match) return amount;
  const [, sign, whole, cents] = match;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign ? "−" : ""}$${grouped}.${cents}`;
}

const DAY_STATUS: Record<string, string> = {
  match: "Matches",
  net_matches: "Net matches, split differs",
  differs: "Differs",
  not_covered: "No statement",
};

const BOOK_STATUS: Record<string, string> = {
  match: "Matches the statement",
  net_matches: "Net matches; some days split differently",
  total_matches: "Totals match; some days differ (dated in another time zone?)",
  differs: "Differs from the statement",
  no_statement: "No statement imported",
};

/** The loss cap's label, with the rule's fraction as the API sends it ("0.90"): no arithmetic, no fixed rule. */
export function lossCapLabel(lossFraction: string | null): string {
  return lossFraction ? `Loss cap (${lossFraction} × losses)` : "Loss cap";
}

/** Which limit the deductible estimate reached, in words. */
export function limitedByText(limitedBy: string | null): string | undefined {
  if (limitedBy === "winnings") return "Limited by your winnings";
  if (limitedBy === "losses") return "Limited by the loss cap";
  return undefined;
}

export function dayStatusText(status: string): string {
  return DAY_STATUS[status] ?? status;
}

export function bookStatusText(status: string): string {
  return BOOK_STATUS[status] ?? status;
}

/** The API's request body limit with a margin for headers the bridge adds. */
export const BODY_MARGIN_BYTES = 1024;

/** Bytes of the JSON request the browser will send (UTF-8, escapes included). */
export function encodedSize(body: unknown): number {
  return new TextEncoder().encode(JSON.stringify(body)).length;
}

export const SPLIT_ADVICE = "This file is too large to send in one piece. Split it by period, for example one file per month, and import each part.";

/** Whether an import body fits the API's limits; the text to show when it does not. */
export function importTooLarge(body: { csv: string }, limits: { csv_characters: number; body_bytes: number }): string | null {
  if (body.csv.length > limits.csv_characters) return SPLIT_ADVICE;
  if (limits.body_bytes > 0 && encodedSize(body) > limits.body_bytes - BODY_MARGIN_BYTES) return SPLIT_ADVICE;
  return null;
}

const PROBLEM_TEXT: Record<string, string> = {
  header_missing: "a column is missing from the header row",
  header_duplicate: "a column name appears twice",
  too_many_columns: "more than 30 columns",
  too_many_rows: "more than 2,000 rows",
  row_shape: "a row has a different number of cells than the header",
  field_too_long: "a cell is longer than 200 characters",
  csv_unreadable: "the file is not readable CSV",
  date_unreadable: "a date cannot be read in the chosen format",
  date_outside_period: "a date is outside the period you entered",
  amount_unreadable: "an amount cannot be read",
  amount_not_cents: "an amount has more than two decimal places",
  amount_out_of_range: "an amount is too large",
  amount_negative: "a stake or payout is negative",
  sportsbook_missing: "a row has no sportsbook",
  sportsbook_too_long: "a sportsbook name is too long",
  too_many_sportsbooks: "more than 25 sportsbooks in one file",
  period_in_future: "the period ends after today",
  period_too_early: "the period starts before 2000",
  period_too_long: "the period is longer than 366 days",
};

/** One line per problem the API listed: "Line 7, Net: an amount has more than two decimal places." */
export function importProblems(details: unknown): string[] {
  const errors = (details as { errors?: { row?: number | null; column?: string | null; code?: string }[] } | null)?.errors;
  if (!Array.isArray(errors)) return [];
  return errors.map((problem) => {
    const where = [problem.row ? `Line ${problem.row}` : null, problem.column ?? null].filter(Boolean).join(", ");
    const what = PROBLEM_TEXT[problem.code ?? ""] ?? problem.code ?? "a problem";
    return `${where ? `${where}: ` : ""}${what}.`;
  });
}

/** What an import or export error says to the user. `records_busy` has its own text: the bridge does not pass `Retry-After` on. */
export function recordsErrorText(status: number, code: string, message: string): string {
  if (status === 413) return SPLIT_ADVICE;
  if (code === "records_busy") return "Records are being prepared for other requests. Try again in a few seconds.";
  if (code === "plan_required") return "Records and tax is included with Premium.";
  return message;
}

/**
 * How long the page waits for the tax-year report: longer than the usual 8 seconds, because
 * the largest year the limits allow takes several seconds to build on a busy server.
 */
export const REPORT_TIMEOUT_MS = 20_000;

export const REPORT_SLOW =
  "This year's records took too long to prepare. Reload the page in a minute. Your statements below can still be imported and deleted.";

/**
 * What the page says when the tax-year report could not be shown, or null to let the error
 * page handle it (a 5xx answer). A refusal, a wait that ran out or an API that did not
 * answer leaves the rest of the page, the statements panel included, usable. Takes the
 * error's fields, not the class, so it stays testable outside the server.
 */
export function reportFailureText(error: unknown): string | null {
  if (!(error instanceof Error)) return null;
  const { name, status, code } = error as Error & { status?: unknown; code?: unknown };
  if (name === "ApiError" && typeof status === "number") {
    if (status >= 500) return null;
    return code === "records_busy" ? "Records are being prepared for other requests. Reload in a few seconds." : error.message;
  }
  if (name === "ApiUnavailableError" || name === "TimeoutError" || name === "AbortError") return REPORT_SLOW;
  return null;
}

/** The file's bytes from the export's base64 text. */
export function base64Bytes(content: string): Uint8Array {
  const binary = atob(content);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/** The device's time zone when it is one the report offers, else the default. */
export function deviceTimeZone(resolved: string | undefined): TimeZone {
  return isTimeZone(resolved) ? resolved : DEFAULT_TIME_ZONE;
}

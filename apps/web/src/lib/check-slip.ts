/**
 * Check My Bet (F01) on the web: what the page shows for an answer of `POST /v1/check-my-bet`.
 * Pure, so it can be tested without a browser. No odds arithmetic happens here: every number
 * shown is a field of the answer, only formatted.
 */
import type { Schemas } from "@oddvex/types";
import { formatDateTime, formatMoney } from "@/lib/format";

export type SlipCheck = Schemas["SlipCheckOut"];
export type CheckedLeg = Schemas["CheckedLegOut"];
export type BetDraft = Schemas["BetDraftOut"];

/** The longest slip the API takes, in characters. */
export const MAX_SLIP_CHARS = 4000;

/** What the leg is, in the words of the match when there is one, else as written. */
export function legTitle(leg: CheckedLeg): string {
  return leg.match?.selection ?? leg.text;
}

/** The game of a matched leg ("Away at Home"), or null. */
export function legGame(leg: CheckedLeg): string | null {
  return leg.match?.event_label ?? null;
}

/**
 * The line under the fair price: how many books it is the mean of, and the time it is as of
 * (archive pricing: when the prices were captured).
 */
export function fairCaption(leg: CheckedLeg, timeZone?: string): string | null {
  if (!leg.fair) return null;
  const books = leg.fair.books_used === 1 ? "1 sportsbook" : `${leg.fair.books_used} sportsbooks`;
  const when = formatDateTime(leg.captured_at ?? leg.as_of, timeZone);
  return `Mean of ${books}, as of ${when}`;
}

/**
 * The line under the combined fair price: how many legs it combines, the fewest books behind any leg's fair price
 * (its sample size) and the time it is as of, all three as the API gives them (`legs_counted`, `fair.min_books_used`,
 * `fair.as_of`). Null when there is no combined fair price.
 */
export function combinedCaption(body: SlipCheck, timeZone?: string): string | null {
  const combined = body.combined;
  if (!combined?.fair) return null;
  const legs = combined.legs_counted === 1 ? "1 leg" : `${combined.legs_counted} legs`;
  const least = combined.fair.min_books_used;
  const books = least === 1 ? "1 sportsbook" : `${least} sportsbooks`;
  return `From ${legs}, each the mean of at least ${books}, as of ${formatDateTime(combined.fair.as_of, timeZone)}`;
}

/**
 * The cost of the offered price per $100 staked, against the fair price, as the API gives it
 * (negative when the offered price pays more than the fair price).
 */
export function costText(cost: number | null | undefined): string | null {
  if (cost === null || cost === undefined) return null;
  return `${formatMoney(cost, { signed: true })} per $100 against the fair price`;
}

const MISSING: Record<string, string> = {
  readable_legs: "every leg read clearly",
  all_legs: "every leg it lists, one per line",
  leg_prices: "a price on every leg",
  stake: "the stake",
  sportsbook: "the sportsbook",
};

/** What the slip needs before it can be logged to the tracker, in words; empty when ready. */
export function missingForLog(body: SlipCheck): string[] {
  return body.log_draft_missing.map((key) => MISSING[key] ?? key);
}

/** Why the slip has no combined price, in the API's words; null when it has one. */
export function combinedReasonText(body: SlipCheck): string | null {
  return body.combined?.status === "cannot_price" ? (body.combined.reason_text ?? null) : null;
}

/**
 * The lines the API read as clearly not a leg (headers, payout lines, and an odds line beside a leg with no price),
 * so the user can see that nothing on the slip was left out. Every other line comes back as a leg or a slip field.
 */
export function ignoredLines(body: SlipCheck): string[] {
  return body.ignored_lines;
}

/** Whether the log draft can be sent to `POST /v1/bets` unchanged. */
export function draftReady(body: SlipCheck): body is SlipCheck & { log_draft: BetDraft } {
  return body.log_draft !== null && body.log_draft !== undefined && body.log_draft_missing.length === 0;
}

/**
 * The value of a `datetime-local` input as an ISO time with the browser's offset, for
 * `placed_at`; null when empty or not a time.
 */
export function placedAtFromInput(value: string): string | null {
  if (!value.trim()) return null;
  const moment = new Date(value);
  return Number.isNaN(moment.getTime()) ? null : moment.toISOString();
}

/** The request body for a typed slip. */
export function slipRequest(text: string, placedAt: string | null): Record<string, string> {
  return placedAt ? { text, placed_at: placedAt } : { text };
}

/** A short count of the answer, for the screen reader and the heading. */
export function answerSummary(body: SlipCheck): string {
  const priced = body.legs.filter((leg) => leg.status === "priced").length;
  const total = body.legs.length;
  const legs = total === 1 ? "1 leg" : `${total} legs`;
  return `${legs}: ${priced} priced, ${total - priced} cannot be priced.`;
}

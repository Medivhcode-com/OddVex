/**
 * Check My Bet (F01) in the app: what the screen shows for an answer of `POST /v1/check-my-bet`. The same rules as
 * the web app's `src/lib/check-slip.ts`. No odds arithmetic happens here: every number shown is a field of the
 * answer, only formatted.
 */
import type { Schemas } from '@oddvex/types';

import { formatMoney } from '@/utils/format';

export type SlipCheck = Schemas['SlipCheckOut'];
export type CheckedLeg = Schemas['CheckedLegOut'];
export type BetDraft = Schemas['BetDraftOut'];

/** The longest slip the API takes, in characters. */
export const MAX_SLIP_CHARS = 4000;

export function legTitle(leg: CheckedLeg): string {
  return leg.match?.selection ?? leg.text;
}

/** The time a leg's fair price is as of: when the archive captured the prices, else when it was priced. */
export function fairTime(leg: CheckedLeg): string {
  return leg.captured_at ?? leg.as_of;
}

/** "Mean of 4 sportsbooks", shown beside the fair price with its time. */
export function booksUsedText(leg: CheckedLeg): string | null {
  if (!leg.fair) return null;
  return leg.fair.books_used === 1 ? 'Mean of 1 sportsbook' : `Mean of ${leg.fair.books_used} sportsbooks`;
}

/**
 * "From 2 legs, each the mean of at least 3 sportsbooks", shown beside the combined fair price with its time
 * (`fair.as_of`). Both numbers are the API's (`legs_counted`, `fair.min_books_used`); null without a combined fair price.
 */
export function combinedBooksText(body: SlipCheck): string | null {
  const combined = body.combined;
  if (!combined?.fair) return null;
  const legs = combined.legs_counted === 1 ? '1 leg' : `${combined.legs_counted} legs`;
  const least = combined.fair.min_books_used;
  return `From ${legs}, each the mean of at least ${least === 1 ? '1 sportsbook' : `${least} sportsbooks`}`;
}

/** The API's cost per $100 against the fair price, signed (negative: the offered price pays more). */
export function costText(cost: number | null | undefined): string | null {
  if (cost === null || cost === undefined) return null;
  return `${formatMoney(cost, { signed: true })} per $100 against the fair price`;
}

const MISSING: Record<string, string> = {
  readable_legs: 'every leg read clearly',
  all_legs: 'every leg it lists, one per line',
  leg_prices: 'a price on every leg',
  stake: 'the stake',
  sportsbook: 'the sportsbook',
};

export function missingForLog(body: SlipCheck): string[] {
  return body.log_draft_missing.map((key) => MISSING[key] ?? key);
}

/** Why the slip has no combined price, in the API's words; null when it has one. */
export function combinedReasonText(body: SlipCheck): string | null {
  return body.combined?.status === 'cannot_price' ? (body.combined.reason_text ?? null) : null;
}

/**
 * The lines the API read as clearly not a leg (headers, payout lines, an odds line beside a leg with no price);
 * every other line comes back as a leg or a slip field.
 */
export function ignoredLines(body: SlipCheck): string[] {
  return body.ignored_lines;
}

export function draftReady(body: SlipCheck): body is SlipCheck & { log_draft: BetDraft } {
  return body.log_draft !== null && body.log_draft !== undefined && body.log_draft_missing.length === 0;
}

/**
 * "2026-03-14 14:05" typed on the phone, read as local time, as an ISO time for `placed_at`. Null when empty;
 * `invalid` when it is not a time in that form, or not a time on the calendar ("2026-02-31 10:00" is refused, not
 * rolled over to 3 March).
 */
export function placedAtFromText(value: string): string | null | 'invalid' {
  const text = value.trim();
  if (!text) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})$/.exec(text);
  if (!match) return 'invalid';
  const [, y, mo, d, h, mi] = match;
  const parts = [y, mo, d, h, mi].map(Number) as [number, number, number, number, number];
  const moment = new Date(parts[0], parts[1] - 1, parts[2], parts[3], parts[4]);
  if (Number.isNaN(moment.getTime())) return 'invalid';
  const read = [moment.getFullYear(), moment.getMonth() + 1, moment.getDate(), moment.getHours(), moment.getMinutes()];
  return read.every((part, index) => part === parts[index]) ? moment.toISOString() : 'invalid';
}

export function slipRequest(text: string, placedAt: string | null): Record<string, string> {
  return placedAt ? { text, placed_at: placedAt } : { text };
}

export function answerSummary(body: SlipCheck): string {
  const priced = body.legs.filter((leg) => leg.status === 'priced').length;
  const total = body.legs.length;
  return `${total === 1 ? '1 leg' : `${total} legs`}: ${priced} priced, ${total - priced} cannot be priced.`;
}

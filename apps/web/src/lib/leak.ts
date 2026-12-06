import type { Schemas } from "@oddvex/types";
import { formatMoney, formatPercent, formatSignedPercent } from "./format";

/**
 * Leak Report (F03) wording for the web page. The API computes every figure and decides every
 * reason and the week navigation; these helpers only choose words for them. No odds or
 * interval arithmetic happens here.
 */
export type LeakWeek = Schemas["LeakWeekOut"];
export type LeakBreakdown = Schemas["LeakBreakdownOut"];
export type LeakBet = Schemas["LeakBetOut"];
export type LeakType = Schemas["LeakTypeOut"];
export type LeakReason = Schemas["LeakReasonOut"];

/** The API path of a week's headline or breakdown. */
export function leakPath(kind: "headline" | "breakdown", week?: string | null): string {
  const base = kind === "headline" ? "/v1/leak-report" : "/v1/leak-report/breakdown";
  return week ? `${base}?week=${encodeURIComponent(week)}` : base;
}

/** Why OddVex cannot give a figure for a bet, in plain words. `maxGapSeconds` comes from the API. */
export function reasonLabel(reason: string, maxGapSeconds?: number | null): string {
  const minutes = maxGapSeconds ? Math.round(maxGapSeconds / 60) : null;
  switch (reason) {
    case "not_a_single":
      return "Not a straight bet with one leg (parlays, same-game parlays and futures are not priced)";
    case "void":
      return "A void bet";
    case "leg_not_structured":
      return "Not a moneyline, spread or total on a known game";
    case "not_captured":
      return "The archive has no capture of this game then";
    case "archive_gap":
      return minutes ? `No capture within ${minutes} minutes before it was placed` : "No capture shortly before it was placed";
    case "archive_pruned":
      return "The archive no longer keeps that capture";
    case "stale_at_placement":
      return "Every price was out of date when it was placed";
    case "stale_at_close":
      return "Every price was out of date at the close";
    case "no_usable_quote":
      return "No open price for this selection";
    case "none_at_your_books":
      return "Not offered at your books";
    case "books_unknown":
      return "Your books are not known yet";
    case "not_closed":
      return "The game has not closed yet";
    case "close_not_captured":
      return minutes ? `No pregame capture within ${minutes} minutes before the start` : "No pregame capture shortly before the start";
    case "placed_after_close":
      return "Placed at or after the last capture before the start";
    case "start_time_passed_upcoming":
      return "The game still showed as not started after its start time, so its close cannot be confirmed";
    case "start_not_seen":
      return "The game was not seen starting (it may have been postponed or cancelled), so it has no close";
    case "placed_in_future":
      return "Its placement time is later than now, so it is not priced yet";
    case "awaiting_capture":
      return "Placed after the latest price capture: not priced until the next capture is in";
    case "price_out_of_range":
      return "The price is outside the range the tracker records";
    default:
      return reason.replaceAll("_", " ");
  }
}

/**
 * The week's dollars paid above the best price: the API's figure, or "n/a" when it gives none or
 * priced no bet (a sum over no bets is not a finding that nothing was paid above the best price).
 */
export function overpaidText(overpaid: number | null | undefined, priced: number | null | undefined): string {
  if (overpaid === null || overpaid === undefined || !priced) return "n/a";
  return formatMoney(overpaid);
}

/** The interval line under a rate: the API's bounds, or why there are none. */
export function intervalText(
  low: number | null | undefined,
  high: number | null | undefined,
  reason: string | null | undefined,
  minSample: number | null | undefined,
  signed = false,
): string {
  const format = signed ? formatSignedPercent : formatPercent;
  if (low !== null && low !== undefined && high !== null && high !== undefined) {
    return `95% interval ${format(low)} to ${format(high)}`;
  }
  if (reason === "too_few_bets") return minSample ? `Not enough bets for an interval (needs ${minSample})` : "Not enough bets for an interval";
  if (reason === "no_variation") return "No interval: every bet had the same rate";
  return "No interval";
}

/** Why the breakdown is missing when its request failed (the headline above it loaded). */
export function breakdownUnavailableText(status: number | null): string {
  if (status === 429) return "Too many Leak Reports were asked for just now, so the breakdown by bet type and bet is not shown. Reload the page in a minute.";
  if (status === 503) return "The price archive is being tidied, so the breakdown by bet type and bet is not shown. Reload the page in a moment.";
  if (status === 403) return "Your plan does not include the breakdown for this week.";
  return "The breakdown by bet type and bet could not be loaded. Reload the page to try again.";
}

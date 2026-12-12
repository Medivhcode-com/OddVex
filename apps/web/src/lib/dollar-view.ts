/**
 * Dollar View (F06): which requests ask the API to restate prices per $100, and the words the screens print around
 * the server's amounts. No odds math: every amount is a number the API computed (`DollarsOut`); this only formats it
 * and, for the "pays more" sentence, drops its sign.
 */
import type { Schemas } from "@oddvex/types";
import { formatMoney } from "@/lib/format";
import type { Profile } from "@/lib/profile";

export const DOLLAR_FLAG = "dollar_view";
export type Dollars = Schemas["DollarsOut"];

/**
 * The 18 operations that take `dollar_view` (services/api `dollar_view/scope.py`), as method and path patterns. A
 * test keeps this list equal to the operations that declare the parameter in `services/api/openapi.json`.
 */
export const DOLLAR_REQUESTS: readonly { method: string; pattern: RegExp; operation: string }[] = [
  { method: "GET", pattern: /^\/v1\/events$/, operation: "list_events" },
  { method: "GET", pattern: /^\/v1\/events\/[^/]+$/, operation: "get_event" },
  { method: "GET", pattern: /^\/v1\/events\/[^/]+\/odds$/, operation: "get_event_odds" },
  { method: "GET", pattern: /^\/v1\/players\/[^/]+$/, operation: "get_player" },
  { method: "GET", pattern: /^\/v1\/players\/[^/]+\/props$/, operation: "get_player_props" },
  { method: "GET", pattern: /^\/v1\/props$/, operation: "list_props" },
  { method: "GET", pattern: /^\/v1\/value$/, operation: "list_value" },
  { method: "GET", pattern: /^\/v1\/bets$/, operation: "list_bets" },
  { method: "POST", pattern: /^\/v1\/bets$/, operation: "create_bet" },
  { method: "POST", pattern: /^\/v1\/bets\/auto-settle$/, operation: "auto_settle_bets" },
  { method: "GET", pattern: /^\/v1\/bets\/(?!summary$|analytics$|export-csv$)[^/]+$/, operation: "get_bet" },
  { method: "PATCH", pattern: /^\/v1\/bets\/[^/]+$/, operation: "update_bet" },
  { method: "POST", pattern: /^\/v1\/bets\/[^/]+\/settle$/, operation: "settle_bet" },
  { method: "POST", pattern: /^\/v1\/quant\/convert$/, operation: "quant_convert" },
  { method: "POST", pattern: /^\/v1\/quant\/no-vig$/, operation: "quant_no_vig" },
  { method: "POST", pattern: /^\/v1\/quant\/ev$/, operation: "quant_ev" },
  { method: "POST", pattern: /^\/v1\/quant\/parlay$/, operation: "quant_parlay" },
  { method: "POST", pattern: /^\/v1\/quant\/clv$/, operation: "quant_clv" },
];

/** Whether a request is one of the 18 (the query string, if any, is ignored). */
export function isDollarRequest(method: string, path: string): boolean {
  const bare = path.split("?")[0];
  const verb = method.toUpperCase();
  return DOLLAR_REQUESTS.some((entry) => entry.method === verb && entry.pattern.test(bare));
}

/** `url` with `dollar_view=true` added to its query. */
export function withDollarView(url: string): string {
  return `${url}${url.includes("?") ? "&" : "?"}dollar_view=true`;
}

/**
 * Whether the account wants Dollar View: only a document that holds `dollar_view: true`. The key is absent while the
 * `dollar_view` flag is off, so with the flag off this is false and nothing is sent.
 */
export function dollarViewOf(profile: Profile | null | undefined): boolean {
  return profile?.dollar_view === true;
}

const TIME = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
const DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "America/New_York" });
const YEAR = new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone: "America/New_York" });

/**
 * "7:30 PM ET": the time of a consensus estimate, in Eastern time (users are in many states). When that is not today
 * in Eastern time (a cached answer, a screen left open overnight), the date comes first: "Dec 2, 7:30 PM ET", and the
 * year too when it is not this year.
 */
export function consensusTime(iso: string, now: Date = new Date()): string {
  const at = new Date(iso);
  const time = `${TIME.format(at)} ET`;
  if (DAY.format(at) === DAY.format(now) && YEAR.format(at) === YEAR.format(now)) return time;
  const day = YEAR.format(at) === YEAR.format(now) ? DAY.format(at) : `${DAY.format(at)}, ${YEAR.format(at)}`;
  return `${day}, ${time}`;
}

const CANNOT_PRICE: Record<NonNullable<Dollars["cannot_price"]>, string> = {
  thin_consensus: "Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.",
  not_compared: "Cannot price the cost: this quote is not compared (stale, suspended or off the consensus line).",
  no_fair_price: "Cannot price the cost: there is no fair price to compare with.",
  not_kept: "Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.",
  probability_out_of_range: "Cannot price the cost: the fair probability is too close to 0 or 1.",
  price_out_of_range: "Cannot price this price in dollars.",
};

const AGAINST: Record<Dollars["fair_basis"] & string, string> = {
  consensus: "the consensus estimate",
  entered_prices: "the no-vig price",
  entered_probability: "the fair price for your probability",
};

export type DollarLines = {
  /** "Risk $100 · win $90.91" */
  riskWin: string;
  /** "Expected cost $2.47 per $100", "Pays $2.50 more than the consensus estimate per $100", or a "Cannot price" sentence. */
  cost: string | null;
  /** What the fair price is: "Fair price: consensus estimate of 5 books, as of 7:30 PM ET". */
  basis: string | null;
};

/** The words around one restatement. Every amount printed is the server's. */
export function dollarLines(d: Dollars, opts: { fairPrice?: boolean } = {}): DollarLines {
  const riskWin = d.won === null || d.won === undefined ? `Risk ${formatMoney(d.risked)}` : `Risk ${formatMoney(d.risked)} · win ${formatMoney(d.won)}`;
  let cost: string | null = null;
  if (d.cannot_price) cost = CANNOT_PRICE[d.cannot_price];
  else if (!opts.fairPrice && d.cost !== null && d.cost !== undefined) {
    const against = d.fair_basis ? AGAINST[d.fair_basis] : "the fair price";
    if (d.cost > 0) cost = `Expected cost ${formatMoney(d.cost)} per $100`;
    else if (d.cost < 0) cost = `Pays ${formatMoney(Math.abs(d.cost))} more than ${against} per $100`;
    // Under half a cent either way rounds to 0.00: the words do not claim exactly nothing.
    else cost = `Expected cost under 1 cent per $100 against ${against}`;
  }
  let basis: string | null = null;
  // A consensus too thin to price against (fewer than 2 books) is not labelled as the fair price: the "cannot price"
  // sentence says why, alone.
  if (d.fair_basis === "consensus" && d.cannot_price !== "thin_consensus" && (d.fair_books ?? 0) > 0) {
    const books = d.fair_books ?? 0;
    const time = d.fair_as_of ? `, as of ${consensusTime(d.fair_as_of)}` : "";
    basis = `Fair price: consensus estimate of ${books} ${books === 1 ? "book" : "books"}${time}`;
  } else if (d.fair_basis === "entered_prices") basis = "No-vig estimate from the prices you entered";
  else if (d.fair_basis === "entered_probability") basis = "Against the win probability you entered";
  return { riskWin, cost, basis };
}

/** The caption a page shows when its answer carries dollar amounts. */
export const DOLLAR_CAPTION = "Dollar View: amounts per $100 risked. Change it in Settings.";

/** Whether any part of an answer carries a restatement (the page then shows the caption). */
export function carriesDollars(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(carriesDollars);
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).some(([key, item]) => (key.endsWith("dollars") && item != null) || carriesDollars(item));
  }
  return false;
}

// ----------------------------------------------------------------- the browser
let browserDollarView = false;

/** Set by the profile provider from the document it holds; read by `clientApi` at call time. */
export function setBrowserDollarView(on: boolean): void {
  browserDollarView = on;
}

export function browserWantsDollarView(): boolean {
  return browserDollarView;
}

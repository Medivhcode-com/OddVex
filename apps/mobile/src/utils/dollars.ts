/**
 * Dollar View (F06): the words around the server's amounts. No odds math: every amount is a number the API computed
 * (`DollarsOut`); this only formats it and, for the "pays more" sentence, drops its sign.
 */
import type { Schemas } from '@oddvex/types';

import { formatMoney } from '@/utils/format';

export type Dollars = Schemas['DollarsOut'];

const TIME = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' });
const DAY = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'America/New_York' });
const YEAR = new Intl.DateTimeFormat('en-US', { year: 'numeric', timeZone: 'America/New_York' });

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

const CANNOT_PRICE: Record<NonNullable<Dollars['cannot_price']>, string> = {
  thin_consensus: 'Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.',
  not_compared: 'Cannot price the cost: this quote is not compared (stale, suspended or off the consensus line).',
  no_fair_price: 'Cannot price the cost: there is no fair price to compare with.',
  not_kept: 'Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.',
  probability_out_of_range: 'Cannot price the cost: the fair probability is too close to 0 or 1.',
  price_out_of_range: 'Cannot price this price in dollars.',
};

const AGAINST: Record<NonNullable<Dollars['fair_basis']>, string> = {
  consensus: 'the consensus estimate',
  entered_prices: 'the no-vig price',
  entered_probability: 'the fair price for your probability',
};

export type DollarLines = { riskWin: string; cost: string | null; basis: string | null };

/** The words around one restatement. Every amount printed is the server's. */
export function dollarLines(d: Dollars, opts: { fairPrice?: boolean } = {}): DollarLines {
  const riskWin = d.won === null || d.won === undefined ? `Risk ${formatMoney(d.risked)}` : `Risk ${formatMoney(d.risked)} · win ${formatMoney(d.won)}`;
  let cost: string | null = null;
  if (d.cannot_price) cost = CANNOT_PRICE[d.cannot_price];
  else if (!opts.fairPrice && d.cost !== null && d.cost !== undefined) {
    const against = d.fair_basis ? AGAINST[d.fair_basis] : 'the fair price';
    if (d.cost > 0) cost = `Expected cost ${formatMoney(d.cost)} per $100`;
    else if (d.cost < 0) cost = `Pays ${formatMoney(Math.abs(d.cost))} more than ${against} per $100`;
    // Under half a cent either way rounds to 0.00: the words do not claim exactly nothing.
    else cost = `Expected cost under 1 cent per $100 against ${against}`;
  }
  let basis: string | null = null;
  // A consensus too thin to price against (fewer than 2 books) is not labelled as the fair price: the "cannot price"
  // sentence says why, alone.
  if (d.fair_basis === 'consensus' && d.cannot_price !== 'thin_consensus' && (d.fair_books ?? 0) > 0) {
    const books = d.fair_books ?? 0;
    const time = d.fair_as_of ? `, as of ${consensusTime(d.fair_as_of)}` : '';
    basis = `Fair price: consensus estimate of ${books} ${books === 1 ? 'book' : 'books'}${time}`;
  } else if (d.fair_basis === 'entered_prices') basis = 'No-vig estimate from the prices you entered';
  else if (d.fair_basis === 'entered_probability') basis = 'Against the win probability you entered';
  return { riskWin, cost, basis };
}

/** The same words as one sentence, for an accessibility label that combines a price and its dollars. */
export function dollarSentence(d: Dollars | null | undefined, opts: { fairPrice?: boolean; basis?: boolean } = {}): string | null {
  if (!d) return null;
  const lines = dollarLines(d, opts);
  return [lines.riskWin, lines.cost, opts.basis === false ? null : lines.basis].filter(Boolean).join('. ');
}

export const DOLLAR_CAPTION = 'Dollar View: amounts per $100 risked. Change it in Settings.';

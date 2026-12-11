/**
 * F06 Dollar View, the "Done when" line on mobile: with the setting on, every listed screen (odds, games, value,
 * props, tracker, calculators, parlay) shows the server's dollar amounts for each price it shows, and asks for them;
 * with it off, nothing is asked and nothing is shown.
 *
 * The answers carry `won` amounts no client could derive from the prices (12.34, 23.45, ...), so a screen that worked
 * an amount out itself would show a different number. Synthetic teams, books and accounts only.
 */
import { fireEvent, render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';

import { setAuthToken, setDollarView } from '@/api/client';
import type { Bet, OddsComparison, ParlayResult, PropAnalysis, PropBoardRow, ValueScreen as ValueScreenData } from '@/api/types';
import { BetCard } from '@/components/bet-card';
import { NoVigCalculator } from '@/components/calculators';
import { GameCard } from '@/components/game-card';
import { ParlayResultView } from '@/components/parlay-builder';
import { DollarViewContext } from '@/providers/dollar-view';
import { GameDetailScreen } from '@/screens/game-detail';
import { PropAnalysisView } from '@/screens/prop-analyzer';
import { PropCard } from '@/screens/props';
import { TrackerScreen } from '@/screens/tracker';
import { ValueScreen } from '@/screens/value';
import { installFetch, jsonResponse } from '@/test/api';
import { liveEvent, moneyline, now, openBet, parlayBet, price, propAnalysis, valueScreen, wonBet } from '@/test/fixtures';
import { fakeSession, WithSession } from '@/test/session';
import type { Dollars } from '@/utils/dollars';

const AS_OF = '2026-11-15T19:59:30Z';

/** A restatement as the API sends it, with a `won` that cannot be worked out from the price. */
function dv(won: number, extra: Partial<Dollars> = {}): Dollars {
  return {
    risked: 100,
    won,
    fair_won: 95.74,
    cost: 2.47,
    fair_probability: 0.51087,
    fair_books: 2,
    fair_basis: 'consensus',
    fair_as_of: AS_OF,
    cannot_price: null,
    ...extra,
  };
}

const win = (amount: number) => new RegExp(`win \\$${amount.toFixed(2).replace('.', '\\.')}$`);

function expectEveryAmount(amounts: number[]) {
  for (const amount of amounts) expect([amount, screen.queryAllByText(win(amount)).length]).toEqual([amount, 1]);
  expect(screen.getAllByTestId('dollar-amounts')).toHaveLength(amounts.length);
}

function expectNoAmounts() {
  expect(screen.queryAllByTestId('dollar-amounts')).toHaveLength(0);
  expect(screen.queryByText(/per \$100/)).toBeNull();
  expect(screen.queryByText(/^Risk \$/)).toBeNull();
}

/** Answers by path (query string included) and records every path asked for. */
function serve(routes: Record<string, unknown>) {
  const { fetchMock } = installFetch();
  const asked: string[] = [];
  fetchMock.mockImplementation(async (url: string) => {
    const path = String(url).replace('http://localhost:8000', '');
    asked.push(path);
    if (!(path in routes)) throw new Error(`Unexpected request to ${path}`);
    return jsonResponse(routes[path]);
  });
  return asked;
}

function On({ on, children }: { on: boolean; children: ReactNode }) {
  return <DollarViewContext value={on}>{children}</DollarViewContext>;
}

beforeEach(() => setDollarView(true));
afterEach(() => {
  setDollarView(false);
  setAuthToken(null);
});

// ------------------------------------------------------------------- odds
const detail = { ...liveEvent, available_markets: ['moneyline'], league_name: 'NFL', has_draw: false, players: [], as_of: moneyline.as_of, data_mode: 'synthetic' };
const [openBook, staleBook, ...closedBooks] = moneyline.books;
const restatedOdds: OddsComparison = {
  ...moneyline,
  books: [
    { ...openBook, outcomes: openBook.outcomes.map((o, i) => ({ ...o, dollars: dv([12.34, 23.45][i]) })) },
    // A stale quote is not compared: the server says so instead of a cost.
    { ...staleBook, outcomes: staleBook.outcomes.map((o, i) => ({ ...o, dollars: dv([34.56, 45.67][i], { cost: null, fair_won: null, fair_probability: null, cannot_price: 'not_compared' }) })) },
    ...closedBooks,
  ],
  consensus: moneyline.consensus && {
    ...moneyline.consensus,
    outcomes: moneyline.consensus.outcomes.map((o, i) => ({ ...o, fair_dollars: dv([56.78, 67.89][i], { cost: 0 }) })),
  },
};

describe('Dollar View on the odds screen', () => {
  it("shows the server's amounts for every quoted price and the consensus, with the consensus labelled", async () => {
    const asked = serve({
      '/v1/events/evt_1?dollar_view=true': detail,
      '/v1/events/evt_1/odds?market=moneyline&dollar_view=true': restatedOdds,
    });
    await render(
      <On on>
        <WithSession value={fakeSession({ user: null })}>
          <GameDetailScreen eventId="evt_1" />
        </WithSession>
      </On>,
    );
    expect(await screen.findByText(win(12.34))).toBeOnTheScreen();
    expectEveryAmount([12.34, 23.45, 34.56, 45.67, 56.78, 67.89]);
    expect(screen.getAllByText('Expected cost $2.47 per $100')).toHaveLength(2);
    expect(screen.getAllByText(/Cannot price the cost: this quote is not compared/)).toHaveLength(2);
    expect(screen.getAllByText(/^Fair price: consensus estimate of 2 books, as of (?:[A-Z][a-z]{2} \d{1,2}, (?:\d{4}, )?)?2:59 PM ET$/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('dollar-caption')).toHaveTextContent('Dollar View: amounts per $100 risked. Change it in Settings.');
    expect(asked.every((path) => path.endsWith('dollar_view=true'))).toBe(true);
  });

  it('asks for nothing and shows nothing with the setting off', async () => {
    setDollarView(false);
    const asked = serve({ '/v1/events/evt_1': detail, '/v1/events/evt_1/odds?market=moneyline': moneyline });
    await render(
      <On on={false}>
        <WithSession value={fakeSession({ user: null })}>
          <GameDetailScreen eventId="evt_1" />
        </WithSession>
      </On>,
    );
    expect(await screen.findAllByText('+118')).not.toHaveLength(0);
    expectNoAmounts();
    expect(screen.queryByTestId('dollar-caption')).toBeNull();
    expect(asked.some((path) => path.includes('dollar_view'))).toBe(false);
  });
});

// ------------------------------------------------------------------ games
describe('Dollar View on the games list', () => {
  it("shows each side's best moneyline restated, and says it in the card's spoken label", async () => {
    const event = {
      ...liveEvent,
      best_moneyline: {
        home: { ...liveEvent.best_moneyline!.home!, dollars: dv(71.23) },
        away: { ...liveEvent.best_moneyline!.away!, dollars: dv(81.23) },
      },
    };
    await render(<GameCard event={event} leagueName="NFL" />);
    expectEveryAmount([71.23, 81.23]);
    expect(screen.getByRole('button').props.accessibilityLabel).toContain('Risk $100.00 · win $81.23');
  });

  it('is the card it was without restatements', async () => {
    await render(<GameCard event={liveEvent} leagueName="NFL" />);
    expectNoAmounts();
  });
});

// ------------------------------------------------------------------ value
describe('Dollar View on the value screen', () => {
  it("shows each row's best price restated and asks for it", async () => {
    const restated: ValueScreenData = {
      ...valueScreen,
      rows: valueScreen.rows.map((row, i) => ({ ...row, best_price_dollars: dv([91.11, 92.22][i]) })),
    };
    const asked = serve({ '/v1/value?dollar_view=true': restated, '/v1/leagues': [{ key: 'nfl', name: 'NFL' }] });
    await render(
      <On on>
        <ValueScreen />
      </On>,
    );
    expect(await screen.findByText(win(91.11))).toBeOnTheScreen();
    expectEveryAmount([91.11, 92.22]);
    expect(screen.getByTestId('dollar-caption')).toHaveTextContent('Dollar View: amounts per $100 risked. Change it in Settings.');
    expect(asked).toContain('/v1/value?dollar_view=true');
    expect(asked).toContain('/v1/leagues');
  });

  it('asks for nothing and shows nothing with the setting off', async () => {
    setDollarView(false);
    const asked = serve({ '/v1/value': valueScreen, '/v1/leagues': [{ key: 'nfl', name: 'NFL' }] });
    await render(
      <On on={false}>
        <ValueScreen />
      </On>,
    );
    expect(await screen.findByText('+105')).toBeOnTheScreen();
    expectNoAmounts();
    expect(screen.queryByTestId('dollar-caption')).toBeNull();
    expect(asked.some((path) => path.includes('dollar_view'))).toBe(false);
  });
});

// ------------------------------------------------------------------ props
describe('Dollar View on the prop screens', () => {
  const row = {
    player: { id: 'ply_1', name: 'Jordan Vale' },
    event: liveEvent,
    market: 'points',
    consensus_line: 22.5,
    l10_hit_rate: 0.5,
    l10_over_count: 5,
    l10_sample: 10,
    best_over: { price: price(-105, 1.95, 0.5122), sportsbook: { key: 'book_a', name: 'Northstar Sports' }, dollars: dv(13.57) },
    best_under: { price: price(-115, 1.87, 0.5349), sportsbook: { key: 'book_b', name: 'Beacon Bets' }, dollars: dv(24.68) },
  } as unknown as PropBoardRow;

  it('shows the best over and under of a board row restated', async () => {
    await render(<PropCard row={row} />);
    expectEveryAmount([13.57, 24.68]);
    expect(screen.getByRole('button').props.accessibilityLabel).toContain('win $24.68');
  });

  it("shows every open offer's over and under restated on the player's prop screen", async () => {
    const restated = {
      ...propAnalysis,
      offers: propAnalysis.offers.map((offer, i) =>
        offer.status === 'open'
          ? { ...offer, over_dollars: offer.over ? dv([35.79, 46.8][i]) : null, under_dollars: offer.under ? dv([57.91, 0][i]) : null }
          : offer,
      ),
    } as PropAnalysis;
    await render(<PropAnalysisView data={restated} now={now} />);
    expectEveryAmount([35.79, 57.91, 46.8]);
  });

  it('are the screens they were without restatements', async () => {
    await render(<PropAnalysisView data={propAnalysis} now={now} />);
    expectNoAmounts();
  });
});

// ---------------------------------------------------------------- tracker
describe('Dollar View on the tracker', () => {
  const notKept = (won: number) => dv(won, { fair_won: null, cost: null, fair_probability: null, fair_books: null, fair_basis: null, fair_as_of: null, cannot_price: 'not_kept' });

  it("shows a bet's price, and each leg of a parlay, restated, and says why there is no cost", async () => {
    const single = { ...openBet, combined_price_dollars: notKept(10.1) } as Bet;
    const parlay = {
      ...parlayBet,
      combined_price_dollars: notKept(263.99),
      legs: parlayBet.legs.map((leg, i) => ({ ...leg, dollars: notKept([20.2, 30.3][i]) })),
    } as Bet;
    await render(
      <>
        <BetCard bet={single} onChanged={() => {}} />
        <BetCard bet={parlay} onChanged={() => {}} />
      </>,
    );
    expectEveryAmount([10.1, 263.99, 20.2, 30.3]);
    expect(screen.getAllByText('Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.')).toHaveLength(4);
  });

  it('is the card it was without restatements', async () => {
    await render(<BetCard bet={parlayBet} onChanged={() => {}} />);
    expectNoAmounts();
  });

  it('loads the open and the settled bets again, with the amounts, when the setting is switched on', async () => {
    setDollarView(false);
    setAuthToken('token-1');
    const OPEN = '/v1/bets?status=pending&limit=1000';
    const SETTLED = '/v1/bets?status=settled&limit=50&offset=0';
    const totals = { settled_count: 1, pending_count: 1, pending_exposure: 25, staked: 50, profit: 22.73, roi: 0.45, wins: 1, losses: 0, pushes: 0, avg_clv: null, clv_sample: 0 };
    const asked = serve({
      '/v1/bets/summary': { totals, by_sport: [], by_market: [], by_sportsbook: [], by_bet_type: [], timeline: [], note: '' },
      [OPEN]: [openBet],
      [SETTLED]: [wonBet],
      [`${OPEN}&dollar_view=true`]: [{ ...openBet, combined_price_dollars: notKept(41.41) }],
      [`${SETTLED}&dollar_view=true`]: [{ ...wonBet, combined_price_dollars: notKept(52.52) }],
      '/v1/leagues': [{ key: 'nfl', name: 'NFL' }],
      '/v1/sync/providers': [],
      '/v1/sync/connections': [],
      '/v1/me/stake-reminder': { weekly_stake_threshold: null, staked_this_week: 0, week_start: '2026-11-09T00:00:00Z', exceeded: false },
    });
    const tracker = (on: boolean) => (
      <On on={on}>
        <WithSession value={fakeSession()}>
          <TrackerScreen />
        </WithSession>
      </On>
    );
    const view = await render(tracker(false));
    expect(await screen.findAllByText('Harbor City Gulls ML')).not.toHaveLength(0);
    expectNoAmounts();
    expect(screen.queryByTestId('dollar-caption')).toBeNull();

    // The profile provider sets both as it renders the new document.
    setDollarView(true);
    await view.rerender(tracker(true));
    expect(await screen.findByText(win(41.41))).toBeOnTheScreen();
    expect(await screen.findByText(win(52.52))).toBeOnTheScreen();
    expect(screen.getByTestId('dollar-caption')).toBeOnTheScreen();
    expect(asked).toContain(`${OPEN}&dollar_view=true`);
    expect(asked).toContain(`${SETTLED}&dollar_view=true`);
    expect(asked.filter((path) => path.startsWith('/v1/bets/summary')).every((path) => !path.includes('dollar_view'))).toBe(true);
  });
});

// ------------------------------------------------------------ calculators
describe('Dollar View on the calculators', () => {
  const noVigOutcome = (label: string, american: number, implied: number, noVig: number, fair: number) => ({
    label,
    price: price(american, 1.9091, implied),
    implied_probability: implied,
    no_vig_probability: noVig,
    fair_price: price(fair, 2, noVig),
  });
  const plain = {
    outcomes: [noVigOutcome('Side 1', -110, 0.5238, 0.5, 100), noVigOutcome('Side 2', -110, 0.5238, 0.5, 100)],
    overround: 0.0476,
    hold: 0.0455,
    method: 'multiplicative',
    steps: [],
  };
  const entered = { fair_books: null, fair_as_of: null, fair_basis: 'entered_prices' as const };
  const restated = {
    ...plain,
    outcomes: plain.outcomes.map((o, i) => ({ ...o, dollars: dv([90.12, 90.13][i], { ...entered, cost: 4.55 }), fair_price_dollars: dv([99.98, 99.99][i], { ...entered, cost: 0 }) })),
  };

  it('asks the server for the amounts and shows each one, against the entered prices', async () => {
    const { fetchMock, sent } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(restated));
    await render(<NoVigCalculator />);
    await fireEvent.press(screen.getByRole('button', { name: 'Remove the vig' }));
    expect(await screen.findByText(win(90.12))).toBeOnTheScreen();
    expectEveryAmount([90.12, 90.13, 99.98, 99.99]);
    expect(screen.getAllByText('Expected cost $4.55 per $100')).toHaveLength(2);
    expect(screen.getAllByText('No-vig estimate from the prices you entered').length).toBeGreaterThan(0);
    expect(sent()[0]).toMatchObject({ method: 'POST', path: '/v1/quant/no-vig?dollar_view=true' });
  });

  it('asks for nothing with the setting off', async () => {
    setDollarView(false);
    const { fetchMock, sent } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(plain));
    await render(<NoVigCalculator />);
    await fireEvent.press(screen.getByRole('button', { name: 'Remove the vig' }));
    expect(await screen.findAllByText(/Overround|Hold/)).not.toHaveLength(0);
    expectNoAmounts();
    expect(sent()[0].path).toBe('/v1/quant/no-vig');
  });

  it("shows the parlay's combined price and each leg restated", async () => {
    const result = {
      legs: [
        { label: 'Leg 1', price: price(118, 2.18, 0.4587), status: 'active', dollars: dv(118.01) },
        { label: 'Leg 2', price: price(-135, 1.74, 0.5745), status: 'active', dollars: dv(74.07) },
      ],
      active_legs: 2,
      dropped_legs: 0,
      combined_decimal: 3.7932,
      combined_price: price(279, 3.7932, 0.263636),
      combined_price_dollars: dv(279.31, { fair_won: null, cost: null, fair_probability: null, fair_books: null, fair_basis: null, fair_as_of: null, cannot_price: 'no_fair_price' }),
      stake: 10,
      payout: 37.93,
      profit: 27.93,
      combined_probability: null,
      probability_status: 'needs_leg_probabilities',
      probability_note: 'not computed: a win probability is required for every leg',
      correlation_warnings: [],
      steps: [],
    } as unknown as ParlayResult;
    await render(<ParlayResultView result={result} />);
    expectEveryAmount([279.31, 118.01, 74.07]);
  });
});

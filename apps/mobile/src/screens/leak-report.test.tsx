import { configure, fireEvent, render, screen } from '@testing-library/react-native';

import { setAuthToken } from '@/api/client';
import type { LeakBreakdown, LeakWeek } from '@/api/types';
import { LeakReportScreen } from '@/screens/leak-report';
import { errorResponse, installFetch, serveRoutes } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { NO_CHANGES } from '@/providers/session';
import { fakeSession, WithSession } from '@/test/session';
import { leakBreakdownUnavailableText, leakIntervalText, leakOverpaidText, leakReasonLabel } from '@/utils/leak';

declare const __dirname: string;

// The findBy waits of this file get 5 s instead of 1 s: on a machine shared by several test runs (load average about
// 12) a first render can take longer than a second. The assertions are unchanged.
configure({ asyncUtilTimeout: 5000 });

const HEADLINE = 'GET /v1/leak-report';
const ENTITLEMENTS = 'GET /v1/me/entitlements';
const BOTH = { leak_report: true, snapshot_archive: true };

const price = (american: number, decimal: number) => ({ american, decimal, fractional: '1/1', implied_probability: 1 / decimal });

const base = {
  week: '2026-W11',
  starts_at: '2026-03-09T00:00:00Z',
  ends_at: '2026-03-16T00:00:00Z',
  complete: false,
  as_of: '2026-03-14T21:10:00Z',
  data_mode: 'synthetic' as const,
  previous_week: '2026-W10',
  next_week: null,
  bets_count: 12,
  max_bets: 200,
  min_interval_sample: 10,
  max_gap_seconds: 1800,
};

const headline: LeakWeek = {
  ...base,
  suppressed: false,
  note: null,
  placement_pruning_possible: false,
  cost: {
    status: 'ok',
    priced: 5,
    not_priced: 7,
    staked: 110,
    overpaid: 1.49,
    share: 0.013545,
    share_low: null,
    share_high: null,
    interval_reason: 'too_few_bets',
    at_or_better: 1,
    reasons: [{ reason: 'not_a_single', count: 1 }, { reason: 'archive_gap', count: 2 }],
  },
  clv: { status: 'ok', sample: 3, average: 0.046036, low: null, high: null, interval_reason: 'too_few_bets', beat_close: 3, pending_close: 1, not_priced: 9, reasons: [] },
  results: { settled: 9, pending: 3, without_amount: 0, sample: 9, staked: 130, profit: 12.42, roi: 0.095538, roi_low: null, roi_high: null, interval_reason: 'too_few_bets' },
};

const breakdown: LeakBreakdown = {
  ...base,
  suppressed: false,
  note: null,
  bets_status: 'ok',
  by_bet_type: [
    { key: 'straight', bets: 11, settled: 8, sample: 8, staked: 120, profit: 22.42, roi: 0.186833, roi_low: null, roi_high: null, interval_reason: 'too_few_bets' },
    { key: 'parlay', bets: 1, settled: 1, sample: 1, staked: 10, profit: -10, roi: -1, roi_low: null, roi_high: null, interval_reason: 'too_few_bets' },
    { key: 'future', bets: 12, settled: 12, sample: 12, staked: 120, profit: 30, roi: 0.25, roi_low: 0.05, roi_high: 0.45, interval_reason: null },
  ],
  bets: [
    {
      bet_id: 'bet_1',
      placed_at: '2026-03-14T17:06:00Z',
      bet_type: 'straight',
      status: 'settled',
      result: 'won',
      stake: 25,
      selection: 'Frostholm Glaciers',
      your_price: price(-110, 1.909),
      best: { price: price(-105, 1.952), sportsbook: { key: 'summit', name: 'Summit (synthetic)' }, captured_at: '2026-03-14T17:00:00Z' },
      overpaid: 0.91,
      clv: 0.017391,
    },
    {
      bet_id: 'bet_2',
      placed_at: '2026-03-14T17:10:00Z',
      bet_type: 'parlay',
      status: 'settled',
      result: 'lost',
      stake: 10,
      selection: null,
      your_price: price(264, 3.64),
      cost_reason: 'not_a_single',
      clv_reason: 'not_a_single',
    },
    {
      bet_id: 'bet_3',
      placed_at: '2026-03-14T17:20:00Z',
      bet_type: 'future',
      status: 'pending',
      result: null,
      stake: 10,
      selection: 'Frostholm Glaciers to win the title',
      your_price: price(500, 6),
      cost_reason: 'not_a_single',
      clv_reason: 'not_a_single',
    },
  ],
};
const NOT_A_SINGLE = 'Not a straight bet with one leg (parlays, same-game parlays and futures are not priced)';

const entitlements = (breakdownOn: boolean) => ({
  plan: breakdownOn ? 'premium' : 'free',
  preview: false,
  features: { leak_report: { enabled: true, limit: null }, 'leak_report.breakdown': { enabled: breakdownOn, limit: null } },
});

async function mount(flags: Record<string, boolean> = BOTH) {
  await render(
    <WithFlags flags={flags}>
      <WithSession value={fakeSession()}>
        <LeakReportScreen />
      </WithSession>
    </WithFlags>,
  );
}

beforeEach(() => setAuthToken('token-1'));
afterEach(() => setAuthToken(null));

describe('wording helpers', () => {
  it("words the API's reasons and intervals without computing anything", () => {
    expect(leakReasonLabel('archive_gap', 1800)).toBe('No capture within 30 minutes before it was placed');
    expect(leakReasonLabel('none_at_your_books')).toBe('Not offered at your books');
    expect(leakReasonLabel('something_new')).toBe('something new');
    expect(leakIntervalText(0.01, 0.02, null, 10)).toBe('95% interval 1.0% to 2.0%');
    expect(leakIntervalText(null, null, 'too_few_bets', 10)).toBe('Not enough bets for an interval (needs 10)');
  });

  it('words not_a_single truly for a one-leg futures bet, and the reasons a bet waits for', () => {
    expect(leakReasonLabel('not_a_single')).toBe(NOT_A_SINGLE);
    expect(leakReasonLabel('placed_in_future')).toBe('Its placement time is later than now, so it is not priced yet');
    expect(leakReasonLabel('awaiting_capture')).toBe('Placed after the latest price capture: not priced until the next capture is in');
    expect(leakReasonLabel('start_not_seen')).toMatch(/not seen starting/);
  });

  it('says why a close cannot be confirmed without denying a capture that was taken', () => {
    expect(leakReasonLabel('close_not_captured', 840)).toBe('No pregame capture within 14 minutes before the start');
    const lagged = leakReasonLabel('start_time_passed_upcoming', 840);
    expect(lagged).toBe('The game still showed as not started after its start time, so its close cannot be confirmed');
    expect(lagged).not.toMatch(/No capture|No pregame capture/);
  });

  it('words no_variation as the same rate, and gives no dollars when no bet was priced', () => {
    expect(leakIntervalText(null, null, 'no_variation', 10)).toBe('No interval: every bet had the same rate');
    expect(leakOverpaidText(1.49, 5)).toBe('$1.49');
    expect(leakOverpaidText(0, 3)).toBe('$0.00');
    expect(leakOverpaidText(0, 0)).toBe('n/a');
    expect(leakOverpaidText(null, null)).toBe('n/a');
  });

  it('has its own words for every reason the API can send', () => {
    type Property = { enum?: string[]; anyOf?: Property[] };
    type Fs = { readFileSync(path: string, encoding: 'utf8'): string };
    const { readFileSync } = jest.requireActual<Fs>('fs');
    const doc = JSON.parse(readFileSync(`${__dirname}/../../../../services/api/openapi.json`, 'utf8')) as {
      components: { schemas: Record<string, { properties: Record<string, Property> }> };
    };
    const reasons = new Set<string>();
    for (const field of ['cost_reason', 'clv_reason']) {
      const property = doc.components.schemas.LeakBetOut.properties[field];
      for (const item of [property, ...(property.anyOf ?? [])]) for (const reason of item.enum ?? []) reasons.add(reason);
    }
    expect(reasons.size).toBeGreaterThanOrEqual(18);
    for (const reason of reasons) expect([reason, leakReasonLabel(reason)]).not.toEqual([reason, reason.split('_').join(' ')]);
  });
});

describe('LeakReportScreen', () => {
  const offFlags: Record<string, boolean>[] = [{}, { leak_report: true }, { snapshot_archive: true }];
  it.each(offFlags)('says it is not available and makes no call while either flag is off (%j)', async (flags) => {
    const { fetchMock } = installFetch();
    await mount(flags);
    expect(screen.getByText('The Leak Report is not available.')).toBeOnTheScreen();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the headline as the API sent it and no breakdown when the plan doesn't include it", async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { [HEADLINE]: headline, [ENTITLEMENTS]: entitlements(false) });
    await mount();
    expect(await screen.findByText('Week 2026-W11')).toBeOnTheScreen();
    expect(screen.getByText('$1.49')).toBeOnTheScreen();
    expect(screen.getByText('1.4%')).toBeOnTheScreen();
    expect(screen.getByText('+4.6%')).toBeOnTheScreen();
    expect(screen.getByText('+$12.42')).toBeOnTheScreen();
    expect(screen.getByText('2 bets: No capture within 30 minutes before it was placed')).toBeOnTheScreen();
    expect(screen.queryByText('Each bet')).toBeNull();
    expect(sent().some((r) => r.path.startsWith('/v1/leak-report/breakdown'))).toBe(false);
  });

  it('adds the breakdown when the plan includes it, and moves between the weeks the API offers', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      [HEADLINE]: headline,
      'GET /v1/leak-report?week=2026-W11': headline,
      'GET /v1/leak-report?week=2026-W10': { ...headline, week: '2026-W10', previous_week: null, next_week: '2026-W11', complete: true },
      'GET /v1/leak-report/breakdown?week=2026-W11': breakdown,
      'GET /v1/leak-report/breakdown?week=2026-W10': { ...breakdown, week: '2026-W10' },
      [ENTITLEMENTS]: entitlements(true),
    });
    await mount();
    expect(await screen.findByText('Each bet')).toBeOnTheScreen();
    // Each bet type with its sample and its interval (or why there is none).
    expect(screen.getByText('straight: 11 bets, 8 in the ROI · $120.00 staked · profit +$22.42 · ROI 18.7%')).toBeOnTheScreen();
    expect(screen.getByText('future: 12 bets, 12 in the ROI · $120.00 staked · profit +$30.00 · ROI 25.0%')).toBeOnTheScreen();
    // Three in the headline panels, two in the bet types (straight, parlay).
    expect(screen.getAllByText('Not enough bets for an interval (needs 10)')).toHaveLength(5);
    expect(screen.getByText('95% interval +5.0% to +45.0%')).toBeOnTheScreen();
    expect(screen.getByText('Paid above: $0.91')).toBeOnTheScreen();
    // The parlay and the one-leg futures bet get the same true wording.
    expect(screen.getAllByText(`Paid above: ${NOT_A_SINGLE}`)).toHaveLength(2);
    expect(screen.getAllByText(`Against the close: ${NOT_A_SINGLE}`)).toHaveLength(2);
    await fireEvent.press(screen.getByRole('button', { name: 'Previous week (2026-W10)' }));
    expect(await screen.findByText('Week 2026-W10')).toBeOnTheScreen();
    expect(sent().map((r) => r.path)).toContain('/v1/leak-report?week=2026-W10');
  });

  it('reads the breakdown again when a bet changes, as the headline is', async () => {
    const { fetchMock, sent } = installFetch();
    let profit = 22.42;
    serveRoutes(fetchMock, {
      [HEADLINE]: headline,
      'GET /v1/leak-report/breakdown?week=2026-W11': () => ({
        ok: true,
        status: 200,
        json: async () => ({ ...breakdown, by_bet_type: [{ ...breakdown.by_bet_type![0], profit }] }),
      }),
      [ENTITLEMENTS]: entitlements(true),
    });
    const tree = (bets: number) => (
      <WithFlags flags={BOTH}>
        <WithSession value={fakeSession({ revision: { ...NO_CHANGES, bets } })}>
          <LeakReportScreen />
        </WithSession>
      </WithFlags>
    );
    const view = await render(tree(0));
    expect(await screen.findByText(/^straight: .* profit \+\$22\.42/)).toBeOnTheScreen();
    profit = 12.42;
    await view.rerender(tree(1));
    expect(await screen.findByText(/^straight: .* profit \+\$12\.42/)).toBeOnTheScreen();
    expect(sent().filter((r) => r.path.startsWith('/v1/leak-report/breakdown'))).toHaveLength(2);
  });

  it('says why the breakdown is missing when its request fails', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [HEADLINE]: headline,
      'GET /v1/leak-report/breakdown?week=2026-W11': () => errorResponse(429, 'rate_limited', 'Too many requests.'),
      [ENTITLEMENTS]: entitlements(true),
    });
    await mount();
    expect(await screen.findByText('Breakdown not shown')).toBeOnTheScreen();
    expect(screen.getByText(leakBreakdownUnavailableText(429))).toBeOnTheScreen();
    expect(screen.getByText('$1.49')).toBeOnTheScreen();
  });

  it('shows the paused note and no figures during Quiet Mode', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [HEADLINE]: { ...base, suppressed: true, note: 'Paused while Quiet Mode is on.', cost: null, clv: null, results: null },
      [ENTITLEMENTS]: entitlements(true),
    });
    await mount();
    expect(await screen.findByText('Paused while Quiet Mode is on.')).toBeOnTheScreen();
    expect(screen.queryByText('Paid above the best price at your books')).toBeNull();
  });

  it("says when the plan doesn't include a week", async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [HEADLINE]: () => errorResponse(403, 'allowance_reached', 'Your plan allows 2 weeks.', { required_plan: 'premium' }),
      [ENTITLEMENTS]: entitlements(false),
    });
    await mount();
    expect(await screen.findByText('Your plan does not include this week or view of the Leak Report; the premium plan does.')).toBeOnTheScreen();
  });
});

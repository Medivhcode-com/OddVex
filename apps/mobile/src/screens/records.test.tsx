import { fireEvent, render, screen } from '@testing-library/react-native';

import { FEATURE_UNAVAILABLE, setAuthToken } from '@/api/client';
import type { RecordsOverview, TaxYearReport } from '@/api/types';
import { bookStatusText, dayStatusText, dollars, lossCapLabel, PREMIUM_LINE, RecordsScreen, WEB_ONLY_LINE } from '@/screens/records';
import { errorResponse, installFetch, serveRoutes } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';

const ZONE = Intl.DateTimeFormat().resolvedOptions().timeZone;
const TZ = ['America/New_York', 'America/Chicago', 'America/Denver', 'America/Phoenix', 'America/Los_Angeles', 'America/Anchorage', 'Pacific/Honolulu', 'UTC'].includes(ZONE)
  ? ZONE
  : 'America/New_York';
const Q = `tz=${encodeURIComponent(TZ)}`;

const overview: RecordsOverview = {
  time_zone: TZ as RecordsOverview['time_zone'],
  current_tax_year: 2026,
  tax_years: [2026, 2025],
  time_zones: ['America/New_York', 'UTC'],
  tracker_sportsbooks: ['Fixture Book A'],
  statements: [],
  limits: { statements: 60, rows: 10000, rows_per_statement: 2000, csv_characters: 60000, body_bytes: 65536, sportsbooks_per_statement: 25, sportsbooks_per_account: 50 },
  used: { statements: 0, rows: 0 },
};

const report: TaxYearReport = {
  tax_year: 2026,
  time_zone: TZ as TaxYearReport['time_zone'],
  as_of: '2026-12-03T15:04:05Z',
  through: '2026-12-03',
  totals: { wagers: 3, winnings: '1145.45', losses: '20.00', net: '1125.45', dated_by_placement: 0, wagers_without_amount: 0 },
  by_sportsbook: [
    {
      sportsbook: 'Fixture Book A', wagers: 3, winnings: '1145.45', losses: '20.00', net: '1125.45', covered_days: 90,
      tracker_covered_winnings: '1145.45', tracker_covered_losses: '20.00', tracker_covered_net: '1125.45',
      statement_wagers: 3, statement_winnings: '1145.45', statement_losses: '20.00', statement_net: '1125.45',
      difference_winnings: '0.00', difference_losses: '0.00', difference_net: '0.00', status: 'match',
    },
  ],
  days: [
    { sportsbook: 'Fixture Book A', date: '2026-01-03', wagers: 2, winnings: '45.45', losses: '20.00', net: '25.45', covered: true, statement_wagers: 2, statement_winnings: '45.45', statement_losses: '20.00', statement_net: '25.45', status: 'match' },
  ],
  missing_periods: [{ sportsbook: 'Fixture Book A', start: '2026-04-01', end: '2026-12-03', days: 247, wagers: 0 }],
  statements: [],
  estimate: null,
  note: 'Winnings and losses come from your settled bets. These are records, not a tax return.',
};

const estimate: NonNullable<TaxYearReport['estimate']> = {
  status: 'estimated', label: 'Estimate, not tax advice', explanation: 'For tax years from 2026, federal law limits deductible gambling losses.',
  as_of: '2026-12-03T15:04:05Z', wagers: 3, wagers_without_amount: 0, winnings: '1145.45', losses: '20.00', loss_fraction: '0.90',
  loss_cap: '18.00', deductible_estimate: '18.00', limited_by: 'losses', checked_on: '2026-12-03', citation: '26 U.S.C. 165(d)',
};

function entitled(enabled: boolean) {
  return { plan: 'premium', preview: false, features: { records_pack: { enabled, limit: null } } };
}

async function mount(flagOn = true) {
  await render(
    <WithFlags flags={{ records_pack: flagOn }}>
      <WithSession value={fakeSession()}>
        <RecordsScreen />
      </WithSession>
    </WithFlags>,
  );
}

beforeEach(() => setAuthToken('token-1'));
afterEach(() => setAuthToken(null));

describe('records helpers', () => {
  it('formats the API text without arithmetic and says statuses in words', () => {
    expect(dollars('1145.45')).toBe('$1,145.45');
    expect(dollars('-50.00')).toBe('−$50.00');
    expect(dollars(null)).toBe('—');
    expect(bookStatusText('no_statement')).toBe('No statement imported');
    expect(dayStatusText('not_covered')).toBe('No statement');
    expect(lossCapLabel('0.90')).toBe('Loss cap (0.90 × losses)');
    expect(lossCapLabel('0.85')).toBe('Loss cap (0.85 × losses)');
  });
});

describe('RecordsScreen', () => {
  it('shows the report, the web-only line and no estimate when the API sends none', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/me/entitlements': entitled(true),
      [`GET /v1/records?${Q}`]: overview,
      [`GET /v1/records/tax-years/2026?${Q}`]: report,
    });
    await mount();
    expect(await screen.findByText('Tax year 2026')).toBeOnTheScreen();
    expect(screen.getByText(WEB_ONLY_LINE)).toBeOnTheScreen();
    expect(screen.getByLabelText('Winnings, $1,145.45')).toBeOnTheScreen();
    expect(screen.getByText('Matches the statement · difference $0.00')).toBeOnTheScreen();
    expect(screen.getByText('Fixture Book A: 2026-04-01 to 2026-12-03, 247 days, 0 bets')).toBeOnTheScreen();
    expect(screen.queryByText('Estimate, not tax advice')).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: 'Show days at Fixture Book A' }));
    expect(screen.getByText('2026-01-03: 2 bets, net $25.45 · Matches')).toBeOnTheScreen();
    expect(sent().every((request) => request.method === 'GET')).toBe(true);
  });

  it('shows the estimate only when the API sends it, labelled with its sample and time', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/me/entitlements': entitled(true),
      [`GET /v1/records?${Q}`]: overview,
      [`GET /v1/records/tax-years/2026?${Q}`]: { ...report, estimate },
    });
    await mount();
    expect(await screen.findByText('Estimate, not tax advice')).toBeOnTheScreen();
    expect(screen.getByText('From 3 settled bets; 0 without an amount left out. Computed 2026-12-03 15:04 UTC.')).toBeOnTheScreen();
    expect(screen.getByLabelText('Deductible losses (estimate), $18.00')).toBeOnTheScreen();
    expect(screen.getByLabelText('Loss cap (0.90 × losses), $18.00')).toBeOnTheScreen();
    expect(screen.getByText('Rule: 26 U.S.C. 165(d). Last checked 2026-12-03.')).toBeOnTheScreen();
  });

  it('asks for no report without the entitlement and names no price', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/me/entitlements': entitled(false),
      [`GET /v1/records?${Q}`]: overview,
    });
    await mount();
    expect(await screen.findByText(PREMIUM_LINE)).toBeOnTheScreen();
    expect(screen.queryByText(/\$\d/)).toBeNull();
    expect(sent().some((request) => request.path.startsWith('/v1/records/tax-years'))).toBe(false);
  });

  it('shows the not-available state while the flag is off and asks nothing', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/me/entitlements': entitled(true),
      [`GET /v1/records?${Q}`]: overview,
    });
    await mount(false);
    expect(await screen.findByText(FEATURE_UNAVAILABLE)).toBeOnTheScreen();
    expect(sent()).toEqual([]);
  });

  it('shows the not-available state when the API says the feature is off', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/me/entitlements': entitled(true),
      [`GET /v1/records?${Q}`]: () => errorResponse(404, 'feature_disabled', 'This feature is not available'),
    });
    await mount();
    expect(await screen.findByText(FEATURE_UNAVAILABLE)).toBeOnTheScreen();
  });
});

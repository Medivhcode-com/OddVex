/**
 * Bet tags (F15) on mobile: the tags screen behind its flag, "Results by tag" with the counts the API sends (ROI over
 * `counted`, average CLV over `clv_sample`), the analytics screen's part, and the flag switching all of it off.
 * Synthetic fixtures only (`data/fixtures/bet_tags/results_expected.json`).
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import { setAuthToken } from '@/api/client';
import type { BetTagList, TagResultRow, TagResults } from '@/api/types';
import { TagResults as TagResultsPanel } from '@/components/tag-results';
import { ExplainRoot, type ExplainState } from '@/components/explain';
import { AnalyticsScreen } from '@/screens/analytics';
import { TAGS_UNAVAILABLE, TagsScreen } from '@/screens/tags';
import { errorResponse, installFetch, jsonResponse, serveRoutes } from '@/test/api';
import { analytics } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';
import { NO_SPREAD } from '@/utils/bet-tags';

const EXPECTED = require('../../../../data/fixtures/bet_tags/results_expected.json') as { rows: Omit<TagResultRow, 'tag_id'>[] };

/** The API's answer for `results_account.json`, plus a row with no spread and one bet without an amount. */
const RESULTS: TagResults = {
  as_of: '2026-03-14T19:30:00Z',
  min_settled_bets: 30,
  tags: [
    ...EXPECTED.rows.map((row, index) => ({ ...row, tag_id: `tag${index}` }) as TagResultRow),
    {
      tag_id: 'tag3',
      name: 'Parlays',
      settled: 31,
      counted: 30,
      unpriced: 1,
      status: 'ok',
      staked: 300,
      profit: -300,
      roi: -1,
      interval_status: 'no_spread',
      roi_low: null,
      roi_high: null,
      clv_sample: 0,
      clv_status: 'not_enough_data',
      avg_clv: null,
    },
  ],
  note: 'Past results do not predict future results.',
};
const TAGS: BetTagList = {
  tags: [
    { id: 'tag0', name: 'Boost', bet_count: 0, created_at: '2026-03-14T19:30:00Z' },
    { id: 'tag2', name: 'Own model', bet_count: 33, created_at: '2026-03-14T19:30:00Z' },
  ],
  limits: { tags_per_account: 100, tags_per_bet: 5, rules_per_account: 20, name_length: 40, import_body_bytes: 64512 },
};
const PREMIUM = {
  plan: 'premium',
  preview: false,
  features: {
    bet_tags: { enabled: true, limit: null },
    'bet_tags.rules': { enabled: true, limit: null },
    'bet_tags.results': { enabled: true, limit: null },
  },
};
const OFF: ExplainState = { enabled: false, explaining: false, open: null, request: jest.fn(), refresh: jest.fn(), done: jest.fn() };

beforeEach(() => setAuthToken('token-1'));
afterEach(() => setAuthToken(null));

type Rendered = { children?: unknown[] };

/** Every text inside a rendered node, joined by spaces. */
function collect(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (!node || typeof node !== 'object') return '';
  return ((node as Rendered).children ?? []).map(collect).join(' ');
}

const RESULTS_FAILED = "Couldn't load results by tag.";
const REFRESH_FAILED = "Couldn't refresh. Showing the last results loaded.";

/** Pull-to-refresh: calls the handler of the refresh control the screen gives its scroll view. */
async function pullToRefresh() {
  const [scroll] = screen.container.queryAll((node) => node.type === 'RCTScrollView' && node.props.refreshControl !== undefined);
  await act(async () => {
    scroll.props.refreshControl.props.onRefresh();
  });
}

/** The text of the results row whose tag is `name`. */
function rowText(name: string): string {
  const row = screen.getAllByTestId('tag-result-row').find((node) => collect(node).trim().startsWith(`${name} `));
  if (!row) throw new Error(name);
  return collect(row);
}

describe('Results by tag', () => {
  async function mountPanel() {
    await render(
      <ExplainRoot state={OFF}>
        <TagResultsPanel results={RESULTS} />
      </ExplainRoot>,
    );
  }

  it("shows 'not enough data' below 30 counted bets, and no figure", async () => {
    await mountPanel();
    const hunch = rowText('Hunch');
    expect(hunch).toContain('Not enough data (29 of 30 settled bets that count)');
    expect(hunch).not.toMatch(/\d+\.\d%/);
    expect(rowText('Boost')).toContain('Not enough data (0 of 30 settled bets that count)');
  });

  it('shows ROI over its own count and average CLV over its own sample', async () => {
    await mountPanel();
    const own = rowText('Own model');
    expect(own).toContain('ROI over 30 bets');
    expect(own).toContain('Average CLV, 31 bets with a closing price');
    expect(own).toContain('−36.4%');
    expect(own).toContain('+36.4%');
    expect(own).toContain('+2.5%');
  });

  it('shows a sentence instead of a range of zero width, and the bets without an amount', async () => {
    await mountPanel();
    const parlays = rowText('Parlays');
    expect(parlays).toContain(NO_SPREAD);
    expect(parlays).toContain('1 bet has no recorded amount');
    expect(parlays.match(/−100\.0%/g)).toHaveLength(1);
  });

  it("keeps the API's order", async () => {
    await mountPanel();
    expect(screen.getAllByTestId('tag-result-row').map((row) => collect(row).trim().split(' ')[0])).toEqual(['Boost', 'Hunch', 'Own', 'Parlays']);
  });
});

describe('TagsScreen', () => {
  async function mount(flags: Record<string, boolean>) {
    await render(
      <WithFlags flags={flags}>
        <WithSession value={fakeSession()}>
          <TagsScreen />
        </WithSession>
      </WithFlags>,
    );
  }

  it('says bet tags are not available and asks the API nothing while the flag is off', async () => {
    const { fetchMock } = installFetch();
    await mount({});
    expect(screen.getByText(TAGS_UNAVAILABLE)).toBeOnTheScreen();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('lists the tags and shows the results here while the analytics screen is off', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/bet-tags': TAGS,
      'GET /v1/bet-tags/rules': [],
      'GET /v1/me/entitlements': PREMIUM,
      'GET /v1/bet-tags/results': RESULTS,
      'POST /v1/bet-tags': () => jsonResponse({ id: 'tag9', name: 'Hunch', bet_count: 0, created_at: '2026-03-14T19:30:00Z' }, 201),
    });
    await mount({ bet_tags: true });
    expect(await screen.findByText('Results by tag')).toBeOnTheScreen();
    expect(screen.getAllByTestId('tag-row')).toHaveLength(2);
    expect(screen.getAllByTestId('tag-result-row')).toHaveLength(4);
    expect(screen.getByText('Not enough data (29 of 30 settled bets that count)')).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: 'Hunch' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Add tag' }));
    await waitFor(() => expect(sent().some((request) => request.method === 'POST')).toBe(true));
    expect(sent().find((request) => request.method === 'POST')).toMatchObject({ path: '/v1/bet-tags', body: { name: 'Hunch' } });
  });

  it('says the results could not be loaded and keeps the rest of the screen when their read fails', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/bet-tags': TAGS,
      'GET /v1/bet-tags/rules': [],
      'GET /v1/me/entitlements': PREMIUM,
      'GET /v1/bet-tags/results': () => errorResponse(500, 'internal_error', 'Something went wrong'),
    });
    await mount({ bet_tags: true });
    expect(await screen.findByText(RESULTS_FAILED)).toBeOnTheScreen();
    expect(screen.getAllByTestId('tag-row')).toHaveLength(2);
    expect(screen.getByText('Bulk rules')).toBeOnTheScreen();
    expect(screen.queryByText('Results by tag')).toBeNull();
  });

  it('keeps the last tags loaded and says so when a pull-to-refresh fails', async () => {
    const { fetchMock } = installFetch();
    let failing = false;
    serveRoutes(fetchMock, {
      'GET /v1/bet-tags': () => (failing ? errorResponse(500, 'internal_error', 'Something went wrong') : jsonResponse(TAGS)),
      'GET /v1/bet-tags/rules': [],
      'GET /v1/me/entitlements': PREMIUM,
      'GET /v1/bet-tags/results': RESULTS,
    });
    await mount({ bet_tags: true });
    expect(await screen.findByText('Results by tag')).toBeOnTheScreen();
    expect(screen.queryByText(REFRESH_FAILED)).toBeNull();
    failing = true;
    await pullToRefresh();
    expect(await screen.findByText(REFRESH_FAILED)).toBeOnTheScreen();
    expect(screen.getAllByTestId('tag-row')).toHaveLength(2);
  });

  it('leaves the results to the analytics screen while it is on', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/bet-tags': TAGS, 'GET /v1/bet-tags/rules': [], 'GET /v1/me/entitlements': PREMIUM });
    await mount({ bet_tags: true, tracker_analytics: true });
    expect(await screen.findByText('Results by tag are on the Analytics screen, with your other breakdowns.')).toBeOnTheScreen();
    expect(sent().map((request) => request.path)).not.toContain('/v1/bet-tags/results');
  });
});

describe('AnalyticsScreen and bet tags', () => {
  async function mount(flags: Record<string, boolean>) {
    await render(
      <WithFlags flags={flags}>
        <WithSession value={fakeSession()}>
          <AnalyticsScreen />
        </WithSession>
      </WithFlags>,
    );
  }

  it('makes only its own request while bet tags is off', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/bets/analytics': analytics });
    await mount({ tracker_analytics: true });
    expect(await screen.findByText('By odds')).toBeOnTheScreen();
    expect(screen.queryByText('Results by tag')).toBeNull();
    expect(sent().map((request) => request.path)).toEqual(['/v1/bets/analytics']);
  });

  it('shows results by tag under the breakdowns while it is on', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/bets/analytics': analytics, 'GET /v1/me/entitlements': PREMIUM, 'GET /v1/bet-tags/results': RESULTS });
    await mount({ tracker_analytics: true, bet_tags: true });
    expect(await screen.findByText('Results by tag')).toBeOnTheScreen();
    expect(screen.getAllByText('ROI over 30 bets')).toHaveLength(2); // Own model and Parlays
    expect(screen.getByText('Average CLV, 31 bets with a closing price')).toBeOnTheScreen();
    expect(screen.getByText('Not enough data (29 of 30 settled bets that count)')).toBeOnTheScreen();
  });

  it('says the results by tag could not be loaded and keeps the breakdowns when their read fails', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/bets/analytics': analytics,
      'GET /v1/me/entitlements': PREMIUM,
      'GET /v1/bet-tags/results': () => errorResponse(500, 'internal_error', 'Something went wrong'),
    });
    await mount({ tracker_analytics: true, bet_tags: true });
    expect(await screen.findByText(RESULTS_FAILED)).toBeOnTheScreen();
    expect(screen.getByText('By odds')).toBeOnTheScreen();
    expect(screen.queryByText('Results by tag')).toBeNull();
  });

  it('reads no results when the plan does not include them', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/bets/analytics': analytics,
      'GET /v1/me/entitlements': { plan: 'free', preview: false, features: { 'bet_tags.results': { enabled: false, limit: null } } },
    });
    await mount({ tracker_analytics: true, bet_tags: true });
    expect(await screen.findByText('By odds')).toBeOnTheScreen();
    await waitFor(() => expect(sent().map((request) => request.path)).toContain('/v1/me/entitlements'));
    expect(sent().map((request) => request.path)).not.toContain('/v1/bet-tags/results');
    expect(screen.queryByText('Results by tag')).toBeNull();
  });
});

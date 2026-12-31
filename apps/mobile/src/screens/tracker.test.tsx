import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';
import { Linking } from 'react-native';

import { setAuthToken } from '@/api/client';
import type { Bet, BetSummary, User } from '@/api/types';
import { NO_CHANGES } from '@/providers/session';
import { TrackerScreen } from '@/screens/tracker';
import { errorResponse, installFetch, jsonResponse } from '@/test/api';
import { lostSyncedBet, openBet, reminderExceeded, user, wonBet } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';

const summary: BetSummary = {
  totals: {
    settled_count: 2,
    pending_count: 1,
    pending_exposure: 25,
    staked: 50,
    profit: -2.27,
    roi: -0.0454,
    wins: 1,
    losses: 1,
    pushes: 0,
    avg_clv: 0.0125,
    clv_sample: 1,
  },
  by_sport: [],
  by_market: [],
  by_sportsbook: [],
  by_bet_type: [],
  timeline: [],
  note: '',
};

const OPEN = '/v1/bets?status=pending&limit=1000';
const settledPage = (offset: number, limit = 50) => `/v1/bets?status=settled&limit=${limit}&offset=${offset}`;
const HELP_LINE = '21+. OddVex does not take wagers. Gambling problem? Call 1-800-MY-RESET (1-800-697-3738).';
const CALL = 'Call the National Problem Gambling Helpline, 1-800-697-3738';

/** Settled bets numbered from the most recently placed: "Settled pick 1" is the newest. */
function settledBets(count: number): Bet[] {
  return Array.from({ length: count }, (_, index) => ({
    ...wonBet,
    id: `settled_${index + 1}`,
    legs: [{ ...wonBet.legs[0], id: `leg_settled_${index + 1}`, selection: `Settled pick ${index + 1}` }],
  }));
}
const withSettled = (count: number): BetSummary => ({ ...summary, totals: { ...summary.totals, settled_count: count } });

function serve(fetchMock: jest.Mock, overrides: Record<string, () => unknown> = {}) {
  const routes: Record<string, () => unknown> = {
    '/v1/bets/summary': () => jsonResponse(summary),
    [OPEN]: () => jsonResponse([openBet]),
    [settledPage(0)]: () => jsonResponse([wonBet, lostSyncedBet]),
    '/v1/leagues': () => jsonResponse([{ key: 'nfl', name: 'NFL' }]),
    '/v1/sync/providers': () => jsonResponse([{ key: 'mock', name: 'Mock Sportsbook', description: '', is_mock: true, requires_credentials: false }]),
    '/v1/sync/connections': () => jsonResponse([]),
    ...overrides,
  };
  fetchMock.mockImplementation(async (url: string) => {
    const path = url.replace('http://localhost:8000', '');
    const route = routes[path];
    if (!route) throw new Error(`Unexpected request to ${path}`);
    return route();
  });
}

beforeEach(() => {
  jest.mocked(router.push).mockClear();
  // One shared mock for the whole file (the React Native Jest preset), which `restoreAllMocks` does not empty.
  jest.mocked(Linking.openURL).mockReset();
  setAuthToken('token-1');
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('TrackerScreen', () => {
  it('invites a signed-out person to log in and loads nothing', async () => {
    const { fetchMock } = installFetch();
    await render(
      <WithSession value={fakeSession({ user: null })}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(screen.getByText('Log in to track your bets')).toBeOnTheScreen();
    expect(screen.getByText('Your bets are private to your account. You can delete them, and your account, at any time.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Log in' }));
    expect(router.push).toHaveBeenCalledWith('/login');
    await fireEvent.press(screen.getByRole('button', { name: 'Create an account' }));
    expect(router.push).toHaveBeenCalledWith('/signup');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText(HELP_LINE)).toBeOnTheScreen();
    expect(screen.getByRole('link', { name: CALL })).toBeOnTheScreen();
  });

  it('carries the helpline while the saved session is still being checked at launch', async () => {
    installFetch();
    await render(
      <WithSession value={fakeSession({ status: 'loading', user: null })}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(screen.getByLabelText('Checking your account')).toBeOnTheScreen();
    expect(screen.getByText(HELP_LINE)).toBeOnTheScreen();
    expect(screen.getByRole('link', { name: CALL })).toBeOnTheScreen();
  });

  it('carries the helpline as a phone link, on the screen and in the sync panel', async () => {
    const openURL = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
    const { fetchMock } = installFetch();
    serve(fetchMock);
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(await screen.findByRole('button', { name: 'Connect Mock Sportsbook' })).toBeOnTheScreen();
    expect(screen.getAllByText(HELP_LINE)).toHaveLength(2);
    const links = screen.getAllByRole('link', { name: CALL });
    expect(links).toHaveLength(2);
    await fireEvent.press(links[0]);
    expect(openURL).toHaveBeenCalledWith('tel:+18006973738');
  });

  it('links to Analytics only while its flag is on', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock);
    const off = await render(
      <WithFlags flags={{ tracker_analytics: false }}>
        <WithSession value={fakeSession()}>
          <TrackerScreen />
        </WithSession>
      </WithFlags>,
    );
    expect(await screen.findByRole('button', { name: 'Log a bet' })).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Open analytics' })).toBeNull();
    await off.unmount();

    await render(
      <WithFlags flags={{ tracker_analytics: true }}>
        <WithSession value={fakeSession()}>
          <TrackerScreen />
        </WithSession>
      </WithFlags>,
    );
    await fireEvent.press(await screen.findByRole('button', { name: 'Open analytics' }));
    expect(router.push).toHaveBeenCalledWith('/analytics');
  });

  // F05: the Records and tax link, one render per test (three renders in one test were slow under load).
  const recordsEntitled = (enabled: boolean) => () =>
    jsonResponse({ plan: 'free', preview: false, features: { records_pack: { enabled, limit: null } } });

  async function mountTracker(recordsOn: boolean) {
    await render(
      <WithFlags flags={{ records_pack: recordsOn }}>
        <WithSession value={fakeSession()}>
          <TrackerScreen />
        </WithSession>
      </WithFlags>,
    );
  }

  it('shows no Records link and asks nothing for it while its flag is off (F05)', async () => {
    const { fetchMock, sent } = installFetch();
    serve(fetchMock, { '/v1/me/entitlements': recordsEntitled(true) });
    await mountTracker(false);
    expect(await screen.findByRole('button', { name: 'Log a bet' })).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Open records' })).toBeNull();
    expect(sent().some((request) => request.path === '/v1/me/entitlements')).toBe(false);
  });

  it('shows no Records link when the server says no (F05)', async () => {
    const { fetchMock, sent } = installFetch();
    serve(fetchMock, { '/v1/me/entitlements': recordsEntitled(false) });
    await mountTracker(true);
    expect(await screen.findByRole('button', { name: 'Log a bet' })).toBeOnTheScreen();
    await waitFor(() => expect(sent().some((request) => request.path === '/v1/me/entitlements')).toBe(true));
    expect(screen.queryByRole('button', { name: 'Open records' })).toBeNull();
  });

  it('links to Records with its flag on and the server saying yes (F05)', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/me/entitlements': recordsEntitled(true) });
    await mountTracker(true);
    await fireEvent.press(await screen.findByRole('button', { name: 'Open records' }));
    expect(router.push).toHaveBeenCalledWith('/records');
  });

  it('shows the performance summary and the open and settled bets', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock);
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(await screen.findByLabelText('Profit, −$2.27')).toBeOnTheScreen();
    expect(screen.getByLabelText('ROI, −4.5%, $50.00 staked')).toBeOnTheScreen();
    expect(screen.getByLabelText('Record, 1-1-0, Won, lost, push')).toBeOnTheScreen();
    expect(screen.getByLabelText('Closing line value, +1.3%, Average, where a closing price was recorded')).toBeOnTheScreen();
    expect(screen.getByLabelText('Open bets, 1, $25.00 at risk')).toBeOnTheScreen();
    expect(screen.getByText('2 settled bets')).toBeOnTheScreen();
    expect(screen.getByText('1 open')).toBeOnTheScreen();
    expect(screen.getByText('2 settled, most recently placed first')).toBeOnTheScreen();
    expect(screen.getByText('OddVex records the bet. It does not place it.')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Settle from final scores' })).toBeOnTheScreen();
    expect(screen.getByText('Won')).toBeOnTheScreen();
    expect(screen.getByText('Lost')).toBeOnTheScreen();
    expect(
      screen.getByText(
        'This connects to a mock sportsbook that returns sample bets. No real sportsbook account is contacted, and OddVex never asks for a sportsbook password.',
      ),
    ).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Connect Mock Sportsbook' })).toBeOnTheScreen();
  });

  it('shows the staking reminder notice at the top once this week is at or above the amount set', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/me/stake-reminder': () => jsonResponse(reminderExceeded) });
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(await screen.findByText('You have reached your weekly staking reminder')).toBeOnTheScreen();
    expect(screen.getByText(/^You have staked \$250\.00 this week\. Your reminder is set at \$200\.00\. This is a reminder, not a limit: OddVex will not stop you logging bets\..*1-800-MY-RESET \(1-800-697-3738\)\.$/)).toBeOnTheScreen();
    // The tracker itself is unchanged: logging a bet is still offered.
    expect(await screen.findByRole('button', { name: 'Log a bet' })).toBeEnabled();
  });

  it('shows no reminder notice below the amount, or when the reminder cannot be loaded', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/me/stake-reminder': () => jsonResponse({ ...reminderExceeded, staked_this_week: 150, exceeded: false }) });
    const view = await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );
    expect(await screen.findByLabelText('Profit, −$2.27')).toBeOnTheScreen();
    expect(screen.queryByText(/confidential help is available/)).toBeNull();
    await view.unmount();

    serve(fetchMock);
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );
    expect(await screen.findByLabelText('Profit, −$2.27')).toBeOnTheScreen();
    expect(screen.queryByText(/confidential help is available/)).toBeNull();
  });

  it('says what to do next when there are no bets', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { [OPEN]: () => jsonResponse([]), [settledPage(0)]: () => jsonResponse([]) });
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(await screen.findByText('No open bets')).toBeOnTheScreen();
    expect(screen.getByText('Bets you log appear here until you settle them.')).toBeOnTheScreen();
    expect(screen.getByText('Settle an open bet to start building your record.')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Settle from final scores' })).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: 'Log a bet' }));
    expect(router.push).toHaveBeenCalledWith('/log-bet');
  });

  it('says the data service cannot be reached and offers a retry', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockRejectedValue(new TypeError('Network request failed'));
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );

    expect(await screen.findByText("OddVex can't reach its data service")).toBeOnTheScreen();
    // The helpline does not depend on anything loading.
    expect(screen.getByText(HELP_LINE)).toBeOnTheScreen();
    expect(screen.getByRole('link', { name: CALL })).toBeOnTheScreen();
    serve(fetchMock);
    await fireEvent.press(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByLabelText('Profit, −$2.27')).toBeOnTheScreen();
  });
});

describe('TrackerScreen with more settled bets than one page', () => {
  // The tests that render 100 to 120 bet cards take 1.7 to 4.7 s each alone on the shared 4-CPU build machine
  // (measured at the base commit and with F06), so under a full parallel run they could pass Jest's default 5 s and
  // fail on time alone. They get MANY_CARDS; no assertion changes.
  const MANY_CARDS = 15_000;
  // Up to 120 bet cards render here, each with its explainable figures (F07). Alone this file passes (15 tests, 7 s);
  // with every suite at once on a shared machine one test passed the default 5 s. The assertions are unchanged.
  jest.setTimeout(20_000);
  const all = settledBets(120);
  const pages = {
    [settledPage(0)]: () => jsonResponse(all.slice(0, 50)),
    [settledPage(50)]: () => jsonResponse(all.slice(50, 100)),
    [settledPage(100)]: () => jsonResponse(all.slice(100, 150)),
  };
  const paths = (fetchMock: jest.Mock) => fetchMock.mock.calls.map(([url]) => String(url).replace('http://localhost:8000', ''));

  async function mount(overrides: Record<string, () => unknown> = {}) {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/bets/summary': () => jsonResponse(withSettled(120)), ...pages, ...overrides });
    const view = await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );
    expect(await screen.findByText('Settled pick 1')).toBeOnTheScreen();
    return { fetchMock, view };
  }

  it('asks for open bets on their own, and for the first page of settled bets', async () => {
    const { fetchMock } = await mount();

    expect(paths(fetchMock)).toContain(OPEN);
    expect(paths(fetchMock)).toContain(settledPage(0));
    expect(paths(fetchMock)).not.toContain('/v1/bets');
    // Both counts are the summary's, not the length of a list.
    expect(screen.getByText('1 open')).toBeOnTheScreen();
    expect(screen.getByText('Showing 50 of 120, most recently placed first')).toBeOnTheScreen();
    expect(screen.getByText('Settled pick 50')).toBeOnTheScreen();
    expect(screen.queryByText('Settled pick 51')).toBeNull();
  });

  it('reaches every older bet with "Show more", a page at a time', async () => {
    const { fetchMock } = await mount();

    await fireEvent.press(screen.getByRole('button', { name: 'Show more settled bets' }));
    expect(await screen.findByText('Settled pick 100')).toBeOnTheScreen();
    expect(paths(fetchMock)).toContain(settledPage(50));
    expect(screen.getByText('Showing 100 of 120, most recently placed first')).toBeOnTheScreen();
    expect(screen.queryByText('Settled pick 101')).toBeNull();

    await fireEvent.press(screen.getByRole('button', { name: 'Show more settled bets' }));
    expect(await screen.findByText('Settled pick 120')).toBeOnTheScreen();
    expect(paths(fetchMock)).toContain(settledPage(100));
    expect(screen.getByText('120 settled, most recently placed first')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Show more settled bets' })).toBeNull();
    // The oldest bet can be edited and deleted like any other.
    expect(screen.getByRole('button', { name: 'Edit Settled pick 120' })).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Delete Settled pick 120' })).toBeOnTheScreen();
    expect(screen.getByText('Settled pick 1')).toBeOnTheScreen();
  }, MANY_CARDS);

  it('offers no "Show more" when the first page holds everything', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock);
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );
    expect(await screen.findByText('2 settled, most recently placed first')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Show more settled bets' })).toBeNull();
  });

  it('keeps the older bets on screen when the list reloads after a change', async () => {
    const { fetchMock, view } = await mount({ [settledPage(0, 100)]: () => jsonResponse(all.slice(0, 100)) });
    await fireEvent.press(screen.getByRole('button', { name: 'Show more settled bets' }));
    expect(await screen.findByText('Settled pick 100')).toBeOnTheScreen();

    // What a settled, edited or deleted bet does: the session's bet counter goes up.
    await view.rerender(
      <WithSession value={fakeSession({ revision: { ...NO_CHANGES, bets: 1 } })}>
        <TrackerScreen />
      </WithSession>,
    );

    await waitFor(() => expect(paths(fetchMock)).toContain(settledPage(0, 100)));
    expect(await screen.findByText('Settled pick 100')).toBeOnTheScreen();
    expect(screen.getByText('Showing 100 of 120, most recently placed first')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Show more settled bets' })).toBeOnTheScreen();
  }, MANY_CARDS);

  it('offers no "Show more" when a full page is everything there is', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/bets/summary': () => jsonResponse(withSettled(50)), [settledPage(0)]: () => jsonResponse(all.slice(0, 50)) });
    await render(
      <WithSession value={fakeSession()}>
        <TrackerScreen />
      </WithSession>,
    );
    expect(await screen.findByText('50 settled, most recently placed first')).toBeOnTheScreen();
    expect(screen.getByText('Settled pick 50')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Show more settled bets' })).toBeNull();
  });

  it('says when the next page could not be loaded and keeps what is on screen', async () => {
    let fail = true;
    await mount({
      [settledPage(50)]: () => (fail ? errorResponse(500, 'server_error', 'Something went wrong') : jsonResponse(all.slice(50, 100))),
    });

    await fireEvent.press(screen.getByRole('button', { name: 'Show more settled bets' }));
    expect(await screen.findByText('Something went wrong')).toBeOnTheScreen();
    expect(screen.getByText('Settled pick 50')).toBeOnTheScreen();
    expect(screen.getByText('Showing 50 of 120, most recently placed first')).toBeOnTheScreen();

    fail = false;
    await fireEvent.press(screen.getByRole('button', { name: 'Show more settled bets' }));
    expect(await screen.findByText('Settled pick 100')).toBeOnTheScreen();
    expect(screen.queryByText('Something went wrong')).toBeNull();
  });
});

describe('TrackerScreen and bet tags (F15)', () => {
  const TAG_LIST = {
    tags: [
      { id: 'tag_boost', name: 'Boost', bet_count: 1, created_at: '2026-03-14T19:30:00Z' },
      { id: 'tag_hunch', name: 'Hunch', bet_count: 0, created_at: '2026-03-14T19:30:00Z' },
    ],
    limits: { tags_per_account: 100, tags_per_bet: 5, rules_per_account: 20, name_length: 40, import_body_bytes: 64512 },
  };
  const paths = (fetchMock: jest.Mock) => fetchMock.mock.calls.map(([url]) => String(url).replace('http://localhost:8000', ''));
  const entitled = (enabled: boolean) => () =>
    jsonResponse({ plan: enabled ? 'premium' : 'free', preview: false, features: { bet_tags: { enabled, limit: null } } });

  async function mountWith(flags: Record<string, boolean>) {
    await render(
      <WithFlags flags={flags}>
        <WithSession value={fakeSession()}>
          <TrackerScreen />
        </WithSession>
      </WithFlags>,
    );
  }

  it('makes exactly the requests of the release before while the flag is off', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock);
    await mountWith({ bet_tags: false });
    expect(await screen.findByText('Settled bets')).toBeOnTheScreen();
    expect(paths(fetchMock).filter((path) => path.startsWith('/v1/bets?'))).toEqual([OPEN, settledPage(0)]);
    expect(paths(fetchMock).some((path) => path.includes('bet-tags') || path.includes('tag'))).toBe(false);
    expect(screen.queryByRole('button', { name: 'Manage tags' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Tags for/ })).toBeNull();
  });

  it('reads the tags, shows them on the bets and filters by one while it is on', async () => {
    const { fetchMock } = installFetch();
    const tagged = { ...wonBet, tag_ids: ['tag_boost'] } as Bet;
    serve(fetchMock, {
      '/v1/me/entitlements': entitled(true),
      '/v1/bet-tags': () => jsonResponse(TAG_LIST),
      [`${OPEN}&include_tags=true`]: () => jsonResponse([{ ...openBet, tag_ids: [] }]),
      [`${settledPage(0)}&include_tags=true`]: () => jsonResponse([tagged, { ...lostSyncedBet, tag_ids: [] }]),
      [`${OPEN}&include_tags=true&tag=tag_boost`]: () => jsonResponse([]),
      [`${settledPage(0)}&include_tags=true&tag=tag_boost`]: () => jsonResponse([tagged]),
    });
    await mountWith({ bet_tags: true });
    expect(await screen.findByLabelText('Tags: Boost')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Manage tags' })).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: 'Boost' }));
    expect(await screen.findByText('Showing 1 with this tag, most recently placed first')).toBeOnTheScreen();
    expect(screen.getByText('No open bets with this tag')).toBeOnTheScreen();
    expect(paths(fetchMock)).toContain(`${settledPage(0)}&include_tags=true&tag=tag_boost`);
  });

  it('asks mayUse first: an account whose plan leaves tags out gets the tracker without them', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, { '/v1/me/entitlements': entitled(false) });
    await mountWith({ bet_tags: true });
    expect(await screen.findByText('Settled bets')).toBeOnTheScreen();
    await waitFor(() => expect(paths(fetchMock)).toContain('/v1/me/entitlements'));
    expect(paths(fetchMock).some((path) => path.includes('bet-tags') || path.includes('tag'))).toBe(false);
    expect(screen.queryByRole('button', { name: 'Manage tags' })).toBeNull();
    expect(screen.queryByText('Something went wrong')).toBeNull();
  });

  it('shows the bets without tags when the tag list cannot be read', async () => {
    const { fetchMock } = installFetch();
    serve(fetchMock, {
      '/v1/me/entitlements': entitled(true),
      '/v1/bet-tags': () => errorResponse(403, 'entitlement_required', 'Not on this plan.'),
    });
    await mountWith({ bet_tags: true });
    await waitFor(() => expect(paths(fetchMock)).toContain('/v1/bet-tags'));
    expect(await screen.findByText('Settled bets')).toBeOnTheScreen();
    expect(paths(fetchMock).filter((path) => path.startsWith('/v1/bets?'))).toEqual([OPEN, settledPage(0)]);
    expect(screen.queryByRole('button', { name: 'Manage tags' })).toBeNull();
    expect(screen.queryByText('Something went wrong')).toBeNull();
  });

  describe('and a change of account', () => {
    const first: User = { ...user, id: 'a'.repeat(32), email: 'first@example.test' };
    const second: User = { ...user, id: 'b'.repeat(32), email: 'second@example.test' };
    const pick = (name: string, tagIds: string[]) => ({
      ...wonBet,
      id: `settled_${name}`,
      legs: [{ ...wonBet.legs[0], id: `leg_${name}`, selection: `${name} pick` }],
      tag_ids: tagIds,
    });
    const tagList = (id: string, name: string) => ({ ...TAG_LIST, tags: [{ id, name, bet_count: 1, created_at: '2026-03-14T19:30:00Z' }] });
    const ownData: Record<string, Record<string, unknown>> = {
      'Bearer token-first': {
        '/v1/bet-tags': tagList('tag_first', 'Boost'),
        [`${OPEN}&include_tags=true`]: [],
        [`${OPEN}&include_tags=true&tag=tag_first`]: [],
        [`${settledPage(0)}&include_tags=true`]: [pick('First', ['tag_first'])],
        [`${settledPage(0)}&include_tags=true&tag=tag_first`]: [pick('First', ['tag_first'])],
      },
      'Bearer token-second': {
        '/v1/bet-tags': tagList('tag_second', 'Hunch'),
        [`${OPEN}&include_tags=true`]: [],
        [`${settledPage(0)}&include_tags=true`]: [pick('Second', [])],
      },
    };

    /** Answers each account's tags and bets by the token sent, as the API does. */
    function serveTwoAccounts(): { path: string; token: string | undefined }[] {
      const { fetchMock } = installFetch();
      serve(fetchMock, { '/v1/me/entitlements': entitled(true) });
      const answerShared = fetchMock.getMockImplementation() as (url: string) => Promise<unknown>;
      const sent: { path: string; token: string | undefined }[] = [];
      fetchMock.mockImplementation(async (url: string, init: { headers: Record<string, string> }) => {
        const path = String(url).replace('http://localhost:8000', '');
        const token = init.headers.authorization;
        sent.push({ path, token });
        const own = token ? ownData[token] : undefined;
        return own && path in own ? jsonResponse(own[path]) : answerShared(url);
      });
      return sent;
    }

    const tracker = (signedIn: User | null) => (
      <WithFlags flags={{ bet_tags: true }}>
        <WithSession value={fakeSession({ user: signedIn })}>
          <TrackerScreen />
        </WithSession>
      </WithFlags>
    );

    /** The first account signed in, with its tag picked or not. */
    async function mountFirst(pickTag: boolean) {
      setAuthToken('token-first');
      const view = await render(tracker(first));
      expect(await screen.findByText('First pick')).toBeOnTheScreen();
      if (!pickTag) return view;
      await fireEvent.press(screen.getByRole('button', { name: 'Boost' }));
      expect(await screen.findByText('Showing 1 with this tag, most recently placed first')).toBeOnTheScreen();
      return view;
    }

    async function expectOnlySecond(view: { rerender: (ui: React.ReactElement) => Promise<void> }, sent: { path: string; token: string | undefined }[]) {
      const before = sent.length;
      setAuthToken('token-second');
      await view.rerender(tracker(second));
      expect(screen.queryByText('First pick')).toBeNull();
      expect(await screen.findByText('Second pick')).toBeOnTheScreen();
      expect(screen.queryByText('First pick')).toBeNull();
      expect(screen.queryByText('Showing 1 with this tag, most recently placed first')).toBeNull();
      const after = sent.slice(before);
      expect(after.filter((request) => request.token !== undefined).every((request) => request.token === 'Bearer token-second')).toBe(true);
      expect(after.some((request) => request.path.includes('tag_first'))).toBe(false);
    }

    it.each([
      ['a tag picked', true],
      ['no tag picked', false],
    ])("shows the next account none of the first's bets, nor sends its tag, with %s", async (_, pickTag) => {
      const sent = serveTwoAccounts();
      const view = await mountFirst(pickTag);
      await expectOnlySecond(view, sent);
    });

    it('shows nothing of the first account after it signs out, nor to the next account', async () => {
      const sent = serveTwoAccounts();
      const view = await mountFirst(true);
      setAuthToken(null);
      await view.rerender(tracker(null));
      expect(await screen.findByText('Log in to track your bets')).toBeOnTheScreen();
      expect(screen.queryByText('First pick')).toBeNull();
      await expectOnlySecond(view, sent);
    });
  });
});

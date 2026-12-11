import { render, screen, userEvent } from '@testing-library/react-native';
import type { ReactElement } from 'react';
import { AccessibilityInfo, useColorScheme } from 'react-native';

import { setAuthToken } from '@/api/client';
import { GameDetailScreen } from '@/screens/game-detail';
import { GamesScreen } from '@/screens/games';
import { TrackerScreen } from '@/screens/tracker';
import { ValueScreen } from '@/screens/value';
import { auditTree, unexplained, type Allowed, type Finding, type Node } from '@/test/a11y';
import { installFetch, jsonResponse } from '@/test/api';
import { flagsAllOn, liveEvent, moneyline, openBet, reminderOff, staleBook, upcomingEvent, valueScreen, wonBet } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { CLEAR_PROFILE, fakeProfile, WithProfile } from '@/test/profile';
import { fakeSession, WithSession } from '@/test/session';
import { colors } from '@/theme';

/**
 * F08 "Done when" line A on the phone: the odds (games, game detail), value and tracker screens in Clear Mode, light
 * and dark, pass the tree audit in src/test/a11y.ts (names, labels, 24 px targets, and 7:1 text contrast, which is
 * stricter than AA's 4.5:1). The audit fails closed; every finding it cannot decide from the tree and that a person
 * has checked is named below with its reason. Synthetic fixtures only.
 */
jest.setTimeout(30_000);
jest.mock('react-native/Libraries/Utilities/useColorScheme', () => ({ __esModule: true, default: jest.fn(() => 'dark') }));

/** Findings accepted after a manual check, each with its reason. Keep this list short and specific. */
const ALLOWED: Allowed[] = [];

const detail = { ...liveEvent, available_markets: ['moneyline', 'spread'], league_name: 'NFL', has_draw: false, players: [], as_of: moneyline.as_of, data_mode: 'synthetic' };
const summary = {
  totals: { settled_count: 1, pending_count: 1, pending_exposure: 25, staked: 50, profit: 2.27, roi: 0.0454, wins: 1, losses: 0, pushes: 0, avg_clv: null, clv_sample: 0 },
  by_sport: [],
  by_market: [],
  by_sportsbook: [],
  by_bet_type: [],
  timeline: [],
  note: '',
};

const ROUTES: Record<string, unknown> = {
  '/v1/events': [liveEvent, upcomingEvent],
  '/v1/leagues': [{ key: 'nfl', name: 'NFL' }],
  '/v1/meta': { data_mode: 'synthetic' },
  '/v1/watchlist': { items: [] },
  '/v1/watchlist/events': [],
  '/v1/events/evt_1': detail,
  '/v1/events/evt_1/odds?market=moneyline': { ...moneyline, books: [...moneyline.books, { ...staleBook, sportsbook: { key: 'oldmill', name: 'Old Mill' } }] },
  '/v1/value': valueScreen,
  '/v1/bets/summary': summary,
  '/v1/bets?status=pending&limit=1000': [openBet],
  '/v1/bets?status=settled&limit=50&offset=0': [wonBet],
  '/v1/sync/providers': [],
  '/v1/sync/connections': [],
  '/v1/me/stake-reminder': reminderOff,
};

/** Requests no route answers. Each screen must load completely, so the audit sees the screen and not an error state. */
let unanswered: string[] = [];

function serve() {
  const { fetchMock } = installFetch();
  fetchMock.mockImplementation(async (url: string) => {
    const path = String(url).replace('http://localhost:8000', '');
    if (!(path in ROUTES)) {
      unanswered.push(path);
      throw new Error(`Unexpected request to ${path}`);
    }
    return jsonResponse(ROUTES[path]);
  });
  return fetchMock;
}

const SCREENS: [string, () => ReactElement, string][] = [
  ['games', () => <GamesScreen />, 'Harbor City Gulls'],
  ['game detail', () => <GameDetailScreen eventId="evt_1" />, 'Old Mill'],
  ['value', () => <ValueScreen />, valueScreen.caveat],
  ['tracker', () => <TrackerScreen />, 'Performance'],
];

async function show(element: ReactElement, waitFor: string) {
  await render(
    <WithFlags flags={flagsAllOn}>
      <WithSession value={fakeSession()}>
        <WithProfile value={fakeProfile(CLEAR_PROFILE)}>{element}</WithProfile>
      </WithSession>
    </WithFlags>,
  );
  expect((await screen.findAllByText(waitFor, { exact: false })).length).toBeGreaterThan(0);
}

function rootBackground(tree: Node | Node[] | null): unknown {
  const first = Array.isArray(tree) ? tree[0] : tree;
  const style = (first?.props.style ?? {}) as object;
  return (Array.isArray(style) ? Object.assign({}, ...style.flat(5).filter(Boolean)) : style).backgroundColor;
}

const show_ = (findings: Finding[]) => findings.map((f) => `${f.rule}: ${f.node}: ${f.detail}`);

const MONEYLINE_ROUTE = ROUTES['/v1/events/evt_1/odds?market=moneyline'];
beforeEach(() => {
  setAuthToken('token-1');
  unanswered = [];
  ROUTES['/v1/events/evt_1/odds?market=moneyline'] = MONEYLINE_ROUTE;
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe.each(['dark', 'light'] as const)('Clear Mode, %s', (scheme) => {
  const palette = scheme === 'light' ? colors.clearLight : colors.clearDark;
  beforeEach(() => jest.mocked(useColorScheme).mockReturnValue(scheme));

  it.each(SCREENS)('the %s screen passes the audit', async (_name, element, waitFor) => {
    serve();
    await show(element(), waitFor);
    const tree = screen.toJSON() as Node | Node[] | null;
    expect(rootBackground(tree)).toBe(palette.bg);
    expect(show_(unexplained(auditTree(tree, palette.bg), ALLOWED))).toEqual([]);
    expect(unanswered).toEqual([]);
  });
});

function hostNodes(tree: Node | (Node | string)[] | string | null, test: (node: Node) => boolean): Node[] {
  if (tree === null || typeof tree === 'string') return [];
  if (Array.isArray(tree)) return tree.flatMap((child) => hostNodes(child, test));
  return [...(test(tree) ? [tree] : []), ...hostNodes(tree.children ?? [], test)];
}

describe('Clear Mode on the phone announces nothing by itself', () => {
  it('a pull-to-refresh with changed prices speaks nothing and marks no price as a live region', async () => {
    const announce = jest.spyOn(AccessibilityInfo, 'announceForAccessibility');
    const fetchMock = serve();
    await show(<GameDetailScreen eventId="evt_1" />, 'Old Mill');
    const before = fetchMock.mock.calls.length;
    const changed = moneyline.books.map((b) => ({ ...b, outcomes: b.outcomes.map((o) => ({ ...o, price: { ...o.price, american: o.price.american + 15 } })) }));
    ROUTES['/v1/events/evt_1/odds?market=moneyline'] = { ...moneyline, books: changed };
    expect(screen.root?.type).toBe('RCTScrollView');
    await userEvent.setup().pullToRefresh(screen.root!);
    expect(await screen.findByText(`+${changed[0].outcomes[0].price.american}`)).toBeOnTheScreen();
    expect(fetchMock.mock.calls.length).toBeGreaterThan(before);
    expect(announce).not.toHaveBeenCalled();
    const live = hostNodes(screen.toJSON() as Node, (node) => ![undefined, 'none'].includes(node.props.accessibilityLiveRegion as string | undefined));
    expect(live.map((node) => node.type)).toEqual([]);
  });
});

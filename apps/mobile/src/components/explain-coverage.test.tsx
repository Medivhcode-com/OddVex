/**
 * F07 Done when, mobile half: every numeric field on the odds, value, prop and tracker screens opens an explanation.
 * Each screen part is rendered from fixtures in explanation mode; every `Text` with a digit must sit inside an
 * explainable (`explain:<id>`) or a figure marked exempt with its reason (`explain-exempt:<reason>`); each
 * explainable's text is the text its accessible name announces; ids are unique; activating one sends the API the
 * path and value it shows.
 */
import { fireEvent, render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { StyleSheet } from 'react-native';

import type { Provenance } from '@/api/explain';
import { bannerText, earliestAsOf, resetWhyRules, valuesAt } from '@/api/explain';
import { BetCard } from '@/components/bet-card';
import { ExplainRoot, ExplainScope, type ExplainState } from '@/components/explain';
import { ConsensusRow, OddsRow } from '@/components/odds-row';
import type { PropBoardRow } from '@/api/types';
import { AnalyticsScreen } from '@/screens/analytics';
import { PropAnalysisView, PropAnalyzerScreen, sampleText, sampleParts } from '@/screens/prop-analyzer';
import { PropCard, PropsScreen } from '@/screens/props';
import { ValueScreen } from '@/screens/value';
import { partsText } from '@/components/explain';
import { installFetch, jsonResponse, serveRoutes } from '@/test/api';
import { WithFlags } from '@/test/flags';
import {
  analytics,
  columns,
  liveEvent,
  moneyline,
  now,
  openBet,
  openBook,
  parlayBet,
  propAnalysis,
  valueScreen,
  wonBet,
} from '@/test/fixtures';
import { fakeSession, WithSession } from '@/test/session';

// Each test renders whole screens in explanation mode. On a cold jest transform cache under load (as in CI, which
// always starts cold) the first test passed the default 5 s; warm, each finishes well inside it. The assertions are
// unchanged.
jest.setTimeout(20_000);

const PROVENANCE = { as_of: '2026-11-15T19:59:30Z', inputs: {}, calls: [], fields: {}, carrier: 'X', tag: 't' } as Provenance;
const EXPLAINING: ExplainState = {
  enabled: true,
  explaining: true,
  open: '1',
  request: jest.fn(),
  refresh: jest.fn(),
  done: jest.fn(),
};
const ANSWER = {
  path: 'holds[0].hold',
  method: 'odds.hold',
  version: 1,
  output: 'hold',
  name: 'Hold',
  summary: ['The share of all money a book keeps.', 'It is how far the implied probabilities add up above 100%.'],
  formula: 'hold = sum(1 / decimal) - 1',
  unrecorded: null,
  value: 0.042,
  value_text: '0.042',
  subjects: [],
  as_of: '2026-11-15T19:59:30Z',
  stored_at: null,
  steps: [],
  arguments: [],
  inputs: [{ name: 'prices', label: 'Decimal prices', rows: [{ label: 'Home', value: '2.18' }], more: 0 }],
  source_books: [{ key: 'book_a', name: 'Northstar Sports' }],
  record: null,
  data_mode: 'synthetic',
};

type Node = { type: unknown; props: Record<string, unknown>; children: (Node | string)[]; parent: Node | null };

function hostNodes(node: Node, out: Node[] = []): Node[] {
  out.push(node);
  for (const child of node.children) if (typeof child !== 'string') hostNodes(child, out);
  return out;
}

function ownText(node: Node): string {
  return node.children.map((child) => (typeof child === 'string' ? child : ownText(child))).join('');
}

function marked(node: Node | null): boolean {
  for (let at = node; at; at = at.parent) {
    const id = at.props.testID;
    if (typeof id === 'string' && (id.startsWith('explain:') || id.startsWith('explain-exempt:'))) return true;
  }
  return false;
}

/**
 * The first view that stops touches from reaching a figure: "none" on the figure or a view around it, or "box-only"
 * on a view around it. A figure behind one shows the explanation chip but cannot be tapped on a device.
 */
function blocker(node: Node): string | null {
  for (let at: Node | null = node; at; at = at.parent) {
    const events = at.props.pointerEvents ?? StyleSheet.flatten(at.props.style as never)?.pointerEvents;
    if (events === 'none' || (at !== node && events === 'box-only')) return `${String(at.type)} pointerEvents="${events}"`;
  }
  return null;
}

/** The digits on screen outside every explainable and every exempt figure; and the ids, checked unique. */
function coverage(): { unexplained: string[]; ids: string[] } {
  // The container holds every rendered element (the root is only the first one).
  const nodes = hostNodes(screen.container as unknown as Node);
  const unexplained = nodes
    .filter((node) => node.type === 'Text' && node.children.some((child) => typeof child === 'string' && /\d/.test(child)))
    .filter((node) => !marked(node))
    .map(ownText);
  const ids = nodes.map((node) => node.props.testID).filter((id): id is string => typeof id === 'string' && id.startsWith('explain:'));
  for (const node of nodes) {
    const id = node.props.testID;
    if (typeof id === 'string' && id.startsWith('explain:')) {
      // The figure shown is the figure announced (and sent to the API): "label: text".
      expect(String(node.props.accessibilityLabel).endsWith(`: ${ownText(node)}`)).toBe(true);
      // And it can be tapped: no view around it stops touches.
      expect({ id, blocker: blocker(node) }).toEqual({ id, blocker: null });
    }
  }
  return { unexplained, ids };
}

function inScope(carrier: string, child: ReactNode, state: ExplainState = EXPLAINING) {
  return (
    <WithFlags flags={{ tap_to_explain: true }}>
      <ExplainRoot state={state}>
        <ExplainScope carrier={carrier} source={{ kind: 'record', provenance: PROVENANCE }}>
          {child}
        </ExplainScope>
      </ExplainRoot>
    </WithFlags>
  );
}

beforeEach(() => resetWhyRules());

describe('every number on the odds screen is explainable', () => {
  it('covers each book row and the consensus, with unique ids', async () => {
    await render(
      inScope(
        'odds:evt_1:moneyline',
        <>
          <OddsRow book={openBook} market="moneyline" columns={columns} hold={0.042} holdIndex={0} bookIndex={0} now={now} />
          <OddsRow book={{ ...openBook, sportsbook: { key: 'book_b', name: 'Second Book' } }} market="moneyline" columns={columns} hold={0.0444} holdIndex={1} bookIndex={1} now={now} />
          <ConsensusRow outcomes={moneyline.consensus.outcomes} booksUsed={moneyline.consensus.books_used} />
        </>,
      ),
    );
    const { unexplained, ids } = coverage();
    // Freshness ages are times, rendered by the shared component: allowed only as ages ("42s ago").
    expect(unexplained.filter((text) => !/ago$/.test(text))).toEqual([]);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toContain('explain:odds:evt_1:moneyline|books[0].outcomes[1].price:note');
    expect(ids).toContain('explain:odds:evt_1:moneyline|holds[1].hold');
    expect(ids).toContain('explain:odds:evt_1:moneyline|books[0].outcomes[0].price');
    expect(ids).toContain('explain:odds:evt_1:moneyline|consensus.outcomes[1].no_vig_probability');
    expect(ids).toContain('explain:odds:evt_1:moneyline|consensus.books_used');
  });

  it('sends the path and the raw value it shows, and renders the answer', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'POST /v1/explain': ANSWER });
    await render(inScope('odds:evt_1:moneyline', <OddsRow book={openBook} market="moneyline" columns={columns} hold={0.042} now={now} />));
    await fireEvent.press(screen.getByTestId('explain:odds:evt_1:moneyline|holds[0].hold'));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(screen.getByText('Formula hold = sum(1 / decimal) - 1')).toBeOnTheScreen();
    // The book's name in the row, and again under "Data from".
    expect(screen.getByText('Data from')).toBeOnTheScreen();
    expect(screen.getAllByText('Northstar Sports')).toHaveLength(2);
    expect(screen.getByText('Synthetic data')).toBeOnTheScreen();
    expect(sent()[0]).toMatchObject({ method: 'POST', path: '/v1/explain', body: { provenance: PROVENANCE, path: 'holds[0].hold', shown: 0.042 } });
  });

  it('shows the API refusal in plain words', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      'POST /v1/explain': () => jsonResponse({ error: { code: 'explanation_mismatch', message: 'x' } }, 409),
    });
    await render(inScope('odds:evt_1:moneyline', <OddsRow book={openBook} market="moneyline" columns={columns} hold={0.042} now={now} />));
    await fireEvent.press(screen.getByTestId('explain:odds:evt_1:moneyline|holds[0].hold'));
    expect(await screen.findByText('This figure has changed. Refresh to see the current figure.')).toBeOnTheScreen();
  });

  it('renders exactly the plain row while the flag is off', async () => {
    await render(<OddsRow book={openBook} market="moneyline" columns={columns} hold={0.042} now={now} />);
    expect(coverage().ids).toEqual([]);
    expect(screen.getByLabelText('Hold 4.2%')).toBeOnTheScreen();
  });

  it('asks for explanation mode when there is no record yet', async () => {
    const request = jest.fn();
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <ExplainRoot state={{ ...EXPLAINING, explaining: false, open: null, request }}>
          <ExplainScope carrier="odds:evt_1:moneyline" source={null}>
            <OddsRow book={openBook} market="moneyline" columns={columns} hold={0.042} now={now} />
          </ExplainScope>
        </ExplainRoot>
      </WithFlags>,
    );
    await fireEvent.press(screen.getByTestId('explain:odds:evt_1:moneyline|holds[0].hold'));
    expect(request).toHaveBeenCalledWith('odds:evt_1:moneyline|holds[0].hold');
  });
});

describe('every number on a tracker bet card is explainable', () => {
  it.each([
    ['open', openBet],
    ['parlay', parlayBet],
    ['won', wonBet],
  ])('covers a %s bet', async (_, bet) => {
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <ExplainRoot state={{ ...EXPLAINING, explaining: false, open: null }}>
          <BetCard bet={bet} onChanged={() => {}} />
        </ExplainRoot>
      </WithFlags>,
    );
    const { unexplained, ids } = coverage();
    expect(unexplained).toEqual([]);
    expect(ids).toContain(`explain:bet:${bet.id}|stake`);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it('explains a bet figure from the account, with no reload', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'POST /v1/bets/explain': ANSWER });
    const { setAuthToken } = jest.requireActual('@/api/client');
    setAuthToken('token-1');
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <ExplainRoot state={{ ...EXPLAINING, explaining: false, open: null }}>
          <BetCard bet={openBet} onChanged={() => {}} />
        </ExplainRoot>
      </WithFlags>,
    );
    await fireEvent.press(screen.getByTestId(`explain:bet:${openBet.id}|stake`));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent()[0]).toMatchObject({ path: '/v1/bets/explain', body: { source: 'bet', bet_id: openBet.id, path: 'stake', shown: openBet.stake } });
    setAuthToken(null);
  });
});

describe('the value screen in explanation mode', () => {
  it('reloads with provenance, explains every number and keeps a why link per row', async () => {
    const { fetchMock, sent } = installFetch();
    const withRecords = { ...valueScreen, rows: valueScreen.rows.map((row) => ({ ...row, provenance: PROVENANCE })) };
    serveRoutes(fetchMock, {
      'GET /v1/value': valueScreen,
      'GET /v1/value?provenance=true': withRecords,
      'GET /v1/leagues': [{ key: 'nfl', name: 'NFL' }],
      'POST /v1/explain': ANSWER,
    });
    await render(
      <WithFlags flags={{ tap_to_explain: true, value_screen: true }}>
        <ValueScreen />
      </WithFlags>,
    );
    const first = await screen.findAllByTestId(/\|edge$/);
    await fireEvent.press(first[0]);
    // The screen reloads its own request with provenance=true, then opens the figure that was tapped.
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent().map((request) => request.path)).toContain('/v1/value?provenance=true');
    const explained = sent().find((request) => request.path === '/v1/explain');
    expect(explained?.body).toMatchObject({ path: 'edge', shown: valueScreen.rows[0].edge });
    expect(screen.getByText(/^Explanations are on\./)).toBeOnTheScreen();

    await fireEvent.press(screen.getByText('Close'));
    const { unexplained } = coverage();
    expect(unexplained.filter((text) => !/ago\.?$/.test(text) && !/Explanations are on/.test(text))).toEqual([]);
    expect(screen.getAllByText('Why is this here?')).toHaveLength(valueScreen.rows.length);
  });
});


const BEST = { price: openBook.outcomes[0].price, sportsbook: { key: 'book_a', name: 'Northstar Sports' } };
const propRow: PropBoardRow = {
  player: propAnalysis.player,
  event: liveEvent,
  market: 'points',
  consensus_line: 22.5,
  best_over: BEST,
  best_under: { ...BEST, price: openBook.outcomes[1].price },
  l10_hit_rate: 0.6,
  l10_over_count: 6,
  l10_sample: 10,
};
const thinRow: PropBoardRow = { ...propRow, player: { ...propRow.player, id: 'plr_2', name: 'Dane Okafor' }, consensus_line: null, best_under: null, l10_hit_rate: null, l10_over_count: 0, l10_sample: 3 };

describe('every number on the props board is explainable', () => {
  it('covers the consensus line, both best prices, the over rate and its sample, with unique ids', async () => {
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <ExplainRoot state={EXPLAINING}>
          {[propRow, thinRow].map((row) => (
            <ExplainScope key={row.player.id} carrier={`propboard:${row.player.id}:${row.market}`} source={{ kind: 'record', provenance: PROVENANCE }}>
              <PropCard row={row} />
            </ExplainScope>
          ))}
        </ExplainRoot>
      </WithFlags>,
    );
    const { unexplained, ids } = coverage();
    expect(unexplained).toEqual([]);
    expect(new Set(ids).size).toBe(ids.length);
    for (const path of ['consensus_line', 'best_over.price', 'best_under.price', 'l10_hit_rate', 'l10_sample']) {
      expect(ids).toContain(`explain:propboard:plr_1:points|${path}`);
    }
  });

  it('reloads the board with provenance and explains the tapped figure with the value it shows', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/props': [propRow],
      'GET /v1/props?provenance=true': [{ ...propRow, provenance: PROVENANCE }],
      'GET /v1/leagues': [{ key: 'nba', name: 'NBA' }],
      'POST /v1/explain': ANSWER,
    });
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <PropsScreen />
      </WithFlags>,
    );
    await fireEvent.press(await screen.findByTestId('explain:propboard:plr_1:points|l10_hit_rate'));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent().map((request) => request.path)).toContain('/v1/props?provenance=true');
    expect(sent().find((request) => request.path === '/v1/explain')?.body).toMatchObject({ provenance: PROVENANCE, path: 'l10_hit_rate', shown: 0.6 });
    expect(screen.getByText(/^Explanations are on\./)).toBeOnTheScreen();
  });

  it('renders the plain card while the flag is off', async () => {
    await render(<PropCard row={propRow} />);
    expect(coverage().ids).toEqual([]);
    expect(screen.getByText('60% (n=10)')).toBeOnTheScreen();
  });
});

describe('every number on the prop analyzer is explainable', () => {
  it('covers the record, the range, the averages, the chart, every offer and the game log, with unique ids', async () => {
    await render(inScope('playerprops:plr_1:points', <PropAnalysisView data={propAnalysis} now={now} />));
    const { unexplained, ids } = coverage();
    // Offer ages are times, rendered by the shared component ("42s ago").
    expect(unexplained.filter((text) => !/ago$/.test(text))).toEqual([]);
    expect(new Set(ids).size).toBe(ids.length);
    const at = (path: string) => `explain:playerprops:plr_1:points|${path}`;
    for (const path of [
      'consensus_line',
      'hit_rate.rate',
      'hit_rate.over_count',
      'hit_rate.sample_size',
      'hit_rate.pushes',
      'hit_rate.ci_low',
      'hit_rate.ci_high',
      'averages.window',
      'averages.season',
      'averages.home',
      'averages.away',
      'offers[0].line',
      'offers[0].over',
      'offers[0].under',
      'offers[1].over',
      'game_log[0].value',
      'game_log[*].value',
    ]) {
      expect(ids).toContain(at(path));
    }
    // The chart's bars carry the game's own index in the answer, not its place in the sorted chart.
    expect(ids).toContain(at('game_log[4].value:chart'));
    expect(ids).toContain(at('consensus_line:chart'));
  });

  it('sends a whole plotted series for the chart, and a single figure for a stat', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'POST /v1/explain': ANSWER });
    await render(inScope('playerprops:plr_1:points', <PropAnalysisView data={propAnalysis} now={now} />));
    await fireEvent.press(screen.getByTestId('explain:playerprops:plr_1:points|game_log[*].value'));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent()[0].body).toMatchObject({ path: 'game_log[*].value', shown: propAnalysis.game_log.map((game) => game.value) });
  });

  it('writes the sample exactly as before with explanations off', () => {
    expect(partsText(sampleParts(propAnalysis.hit_rate))).toBe(sampleText(propAnalysis.hit_rate));
    const noPush = { ...propAnalysis.hit_rate, pushes: 0 };
    expect(partsText(sampleParts(noPush))).toBe(sampleText(noPush));
  });

  it('reloads the analysis with provenance on the first tap', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      'GET /v1/players/plr_1/props': propAnalysis,
      'GET /v1/players/plr_1/props?window=10&split=all': propAnalysis,
      'GET /v1/players/plr_1/props?window=10&split=all&provenance=true': { ...propAnalysis, provenance: PROVENANCE },
      'POST /v1/explain': ANSWER,
    });
    await render(
      <WithFlags flags={{ tap_to_explain: true }}>
        <PropAnalyzerScreen playerId="plr_1" />
      </WithFlags>,
    );
    await fireEvent.press(await screen.findByTestId('explain:playerprops:plr_1:points|averages.window'));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent().some((request) => request.path.includes('provenance=true'))).toBe(true);
    expect(sent().find((request) => request.path === '/v1/explain')?.body).toMatchObject({ path: 'averages.window', shown: 23.4 });
  });
});

describe('every number on the analytics screen is explainable', () => {
  it('covers the overview, every breakdown row, the runs, closing line value and stake sizes', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/bets/analytics': analytics, 'POST /v1/bets/explain': ANSWER });
    const { setAuthToken } = jest.requireActual('@/api/client');
    setAuthToken('token-1');
    await render(
      <WithSession value={fakeSession()}>
        <WithFlags flags={{ tap_to_explain: true, tracker_analytics: true }}>
          <AnalyticsScreen />
        </WithFlags>
      </WithSession>,
    );
    await screen.findByText('Overview');
    const { unexplained, ids } = coverage();
    expect(unexplained).toEqual([]);
    expect(new Set(ids).size).toBe(ids.length);
    for (const path of [
      'average_stake',
      'average_odds',
      'settled_count',
      'by_odds_band[1].bets',
      'by_odds_band[1].staked',
      'by_odds_band[1].profit',
      'by_odds_band[1].roi',
      'by_odds_band[1].win_rate',
      'by_weekday[6].bets',
      'by_month[1].roi',
      'current_streak.length',
      'longest_win_streak',
      'longest_loss_streak',
      'clv.average',
      'clv.sample',
      'clv.share_beating_close',
      'clv.buckets[2].count',
      'stake_distribution[1].bets',
      'stake_distribution[1].staked',
    ]) {
      expect(ids).toContain(`explain:analytics|${path}`);
    }
    // The server rebuilds the figure from the account: no reload, the raw value sent.
    await fireEvent.press(screen.getByTestId('explain:analytics|by_month[1].roi'));
    expect(await screen.findByText('The share of all money a book keeps.')).toBeOnTheScreen();
    expect(sent().find((request) => request.path === '/v1/bets/explain')?.body).toMatchObject({
      source: 'analytics',
      path: 'by_month[1].roi',
      shown: analytics.by_month[1].roi,
    });
    setAuthToken(null);
  });
});

describe('the explanation-mode banner', () => {
  it('writes the data time for people, not as an ISO string', () => {
    const text = bannerText('2026-03-14T19:30:00Z', 'America/New_York');
    expect(text).toBe('Explanations are on. Figures as of Sat, Mar 14, 3:30 PM; live updates are paused.');
    expect(text).not.toContain('2026-03-14T19:30:00Z');
    expect(bannerText(null)).toBe('Explanations are on. Live updates are paused.');
    expect(bannerText('not a time')).toBe('Explanations are on. Live updates are paused.');
  });

  it("takes the earliest data time of a screen's records", () => {
    expect(earliestAsOf(['2026-03-14T19:30:00Z', null, '2026-03-14T19:29:10Z', undefined])).toBe('2026-03-14T19:29:10Z');
    expect(earliestAsOf([null, undefined, 'not a time'])).toBeNull();
  });
});

describe('reading a value by its P0.2 path', () => {
  it('reads one plotted series as P0.2 extracts it: the values, not the items', () => {
    expect(valuesAt(propAnalysis, 'game_log[*].value')).toEqual(propAnalysis.game_log.map((game) => game.value));
    expect(valuesAt({ log: [{ value: 4 }, null] }, 'log[*].value')).toEqual([4, null]);
    expect(valuesAt(propAnalysis, 'game_log[1].value')).toBe(19);
    expect(valuesAt(propAnalysis, 'hit_rate.rate.x')).toBeUndefined();
  });
});

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';

import type { ScorecardIndex, ScorecardRecord, ScorecardRecordPage, ScorecardSeries, ScorecardSummary } from '@/api/types';
import {
  ABSTENTION_LABELS,
  beatCloseText,
  closingReasonText,
  EDGE_NOTE,
  figureDetail,
  figureValue,
  NOT_AVAILABLE,
  PLAN_REQUIRED,
  QUIET,
  resultText,
  ScorecardsScreen,
} from '@/screens/scorecards';
import { ToolsScreen } from '@/screens/tools';
import { errorResponse, installFetch, jsonResponse, serveRoutes } from '@/test/api';
import { BANNED_COPY } from '@/test/banned-copy';
import { WithFlags } from '@/test/flags';
import { flagsAllOn } from '@/test/fixtures';
import { screenStrings } from '@/test/strings';
import { formatDateTime } from '@/utils/format';

const brief = {
  id: 3,
  signal_method: 'value.best_vs_consensus',
  signal_version: 1,
  scoring_method: 'scorecard.value_flag',
  scoring_version: 1,
  rules_version: 1,
  started_at: '2026-03-20T12:00:00Z',
  current: true,
  as_of: '2026-03-22T12:33:00Z',
  records: 33,
  games_with_records: 30,
  games_considered: 32,
  full: false,
};

const index: ScorecardIndex = {
  data_mode: 'synthetic',
  as_of: brief.as_of,
  signals: [{ key: 'value_flags', name: 'Value flags', description: 'Fixture description of value flags.', series: [brief] }],
};

const figure = (value: number | null, low: number | null, high: number | null, n = 33, games = 30) => ({ sample_size: n, games, value, ci_low: low, ci_high: high });

const summary: ScorecardSummary = {
  records: 33,
  games: 30,
  min_sample: 30,
  min_games: 30,
  confidence_level: 0.95,
  mean_clv: figure(0.0042, -0.003, 0.0114),
  beat_close_rate: figure(0.6, 0.423201, 0.754096),
  beat_close_count: 18,
  results: { won: 16, lost: 14, push: 1, no_result: 2 },
  records_without_close: { no_closing_capture: 1, line_not_quoted_at_close: 1, too_few_books_at_close: 1 },
  calibration: [
    { low: 0, high: 0.2, sample_size: 0, games: 0, mean_predicted: null, won: 0, observed_rate: null, ci_low: null, ci_high: null },
    { low: 0.4, high: 0.6, sample_size: 30, games: 30, mean_predicted: 0.5, won: 16, observed_rate: 0.533333, ci_low: 0.36142, ci_high: 0.697679 },
  ],
  mean_edge_at_flag: figure(null, null, null, 12, 9),
};

const detail: ScorecardSeries = {
  signal: 'value_flags',
  series: brief,
  data_mode: 'synthetic',
  as_of: brief.as_of,
  method: 'Fixture method text.',
  scoring: 'Fixture scoring text.',
  limits: ['Fixture limit one.', 'Fixture limit two.'],
  summary,
  abstentions: {
    games_scored: 30,
    games_archive_pruned: 0,
    games_error: 0,
    games_no_live_capture: 1,
    games_listed_upcoming: 1,
    games_without_closing: 1,
    games_without_final: 0,
    games_with_capture_gaps: 0,
    captures_read: 300,
    captures_skipped: 0,
    outcome_checks: 1200,
    outcome_abstentions: 300,
    flags_over_cap: 0,
    flag_errors: 0,
  },
};

function record(id: number): ScorecardRecord {
  return {
    id,
    flagged_at: '2026-03-21T13:00:00Z',
    scored_at: '2026-03-22T12:00:00Z',
    event: {
      id: `evt_${id}`,
      league: 'nba',
      start_time: '2026-03-21T14:00:00Z',
      home_team: { id: 'h', name: 'Harbor City Gulls', abbreviation: 'HCG' },
      away_team: { id: 'a', name: 'Iron Valley Forge', abbreviation: 'IVF' },
    },
    market: 'spread',
    outcome_key: 'away',
    outcome_name: 'Iron Valley Forge',
    line: 3.5,
    sportsbook: { key: 'cedar', name: 'Cedar Book' },
    price: { american: 105, decimal: 2.05, fractional: '21/20', implied_probability: 0.487805 },
    consensus_probability: 0.5,
    books_in_consensus: 2,
    edge: 0.025,
    closing_captured_at: '2026-03-21T13:54:00Z',
    closing_probability: 0.489177,
    closing_books: 2,
    clv: id % 2 ? 0.002813 : null,
    beat_close: id % 2 ? true : null,
    closing_reason: id % 2 ? null : 'too_few_books_at_close',
    result: 'won',
  };
}

/** Pull-to-refresh: calls the handler of the refresh control the screen gives its scroll view. */
async function pullToRefresh() {
  const [scroll] = screen.container.queryAll((node) => node.type === 'RCTScrollView' && node.props.refreshControl !== undefined);
  await act(async () => {
    scroll.props.refreshControl.props.onRefresh();
  });
}

function named(base: ScorecardRecord, away: string): ScorecardRecord {
  return { ...base, event: { ...base.event, away_team: { id: `a_${base.id}`, name: away, abbreviation: 'FXT' } } };
}

const page1: ScorecardRecordPage = { data_mode: 'synthetic', series_id: 3, as_of: brief.as_of, next_before: 9, records: [record(11), record(10)] };
const page2: ScorecardRecordPage = { data_mode: 'synthetic', series_id: 3, as_of: brief.as_of, next_before: null, records: [record(9)] };

const ROUTES = {
  'GET /v1/scorecards': index,
  'GET /v1/scorecards/value_flags/series/3': detail,
  'GET /v1/scorecards/value_flags/series/3/records?limit=50': page1,
  'GET /v1/scorecards/value_flags/series/3/records?before=9&limit=50': page2,
};

beforeEach(() => jest.mocked(router.push).mockClear());

describe('scorecard wording', () => {
  it('shows a figure with its sample size, games and interval, or why it is withheld', () => {
    expect(figureValue(summary.mean_clv, 'signed')).toBe('+0.42%');
    expect(figureDetail(summary.mean_clv, 'signed', summary)).toBe('n = 33 in 30 games; 95% interval −0.30% to +1.14%');
    expect(figureValue(summary.mean_edge_at_flag, 'signed')).toBe('Not enough data');
    expect(figureDetail(summary.mean_edge_at_flag, 'signed', summary)).toBe('n = 12 in 9 games; 30 records in 30 games needed');
  });

  it('puts the comparison, the closing reason and the result in words', () => {
    expect([beatCloseText(true), beatCloseText(false), beatCloseText(null)]).toEqual(['Yes', 'No', 'Not compared']);
    expect(closingReasonText('no_closing_capture')).toBe('No capture close enough to the start');
    expect([resultText('won'), resultText('push'), resultText(null)]).toEqual(['Won', 'Push', 'No result']);
  });
});

describe('ScorecardsScreen', () => {
  it('shows the figures with n, games and interval, calibration, the edge note, abstentions and limits', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);

    expect(await screen.findByText('Compared with the closing line')).toBeOnTheScreen();
    expect(screen.getByText('+0.42%')).toBeOnTheScreen();
    expect(screen.getByText('n = 33 in 30 games; 95% interval −0.30% to +1.14%')).toBeOnTheScreen();
    expect(screen.getByText('60.0%')).toBeOnTheScreen();
    expect(screen.getByText('n = 33 in 30 games; 95% interval 42.3% to 75.4%')).toBeOnTheScreen();
    expect(screen.getAllByText('Not enough data')).toHaveLength(2); // the empty bin and the edge
    expect(screen.getByText('n = 12 in 9 games; 30 records in 30 games needed')).toBeOnTheScreen();
    expect(screen.getByText(EDGE_NOTE)).toBeOnTheScreen();
    expect(screen.getByLabelText('Games never seen in progress: 1')).toBeOnTheScreen();
    expect(screen.getByText('Fixture method text.')).toBeOnTheScreen();
    expect(screen.getByText('• Fixture limit two.')).toBeOnTheScreen();
    expect(screen.getByText('Preview data')).toBeOnTheScreen();
    expect(await screen.findAllByText('Iron Valley Forge at Harbor City Gulls')).toHaveLength(2);
    expect(screen.getByLabelText(/Iron Valley Forge \+3\.5, spread\. \+105 at Cedar Book\..*CLV \+0\.28%\. Beat the close: Yes\. Result: Won\.$/)).toBeOnTheScreen();
    expect(screen.getByText(/No closing line: Fewer than 2 books quoted it at the close\. Beat the close: Not compared/)).toBeOnTheScreen();
  });

  it('time-stamps every record and gives the figures their as-of time (hard rule 2)', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);
    await screen.findAllByText('Iron Valley Forge at Harbor City Gulls');
    const flagged = formatDateTime(record(11).flagged_at);
    const scored = formatDateTime(record(11).scored_at);
    expect(screen.getByText(`Series 3 (current), recorded under value.best_vs_consensus version 1, scorecard.value_flag version 1, builder rules version 1. Started ${formatDateTime(brief.started_at)}; figures as of the game scored ${formatDateTime(detail.as_of as string)}.`)).toBeOnTheScreen();
    expect(screen.getAllByText(`Flagged ${flagged}. Scored ${scored}.`)).toHaveLength(2);
    expect(screen.getByLabelText(new RegExp(`^Flagged ${flagged}\\. Scored ${scored}\\. Iron Valley Forge at Harbor City Gulls\\. Iron Valley Forge \\+3\\.5, spread\\. .*CLV \\+0\\.28%`))).toBeOnTheScreen();
  });

  it('shows every coverage count the API sends, in the web page order', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);
    await screen.findByText('Compared with the closing line');
    const keys = Object.keys(detail.abstentions);
    expect(Object.keys(ABSTENTION_LABELS).sort()).toEqual([...keys].sort());
    for (const key of keys) {
      const label = ABSTENTION_LABELS[key as keyof typeof ABSTENTION_LABELS];
      expect(screen.getByLabelText(`${label}: ${detail.abstentions[key as keyof typeof detail.abstentions]}`)).toBeOnTheScreen();
    }
    expect(screen.getByLabelText('Pregame captures read: 300')).toBeOnTheScreen();
    expect(screen.getByLabelText('Flags whose calculation refused: 0')).toBeOnTheScreen();
  });

  it('breaks down the records without a close, and gives each bin its mean consensus and each record its closing probability', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);
    await screen.findAllByText('Iron Valley Forge at Harbor City Gulls');
    expect(
      screen.getByText(
        'Results: 16 won, 14 lost, 1 push, 2 without a result. Without a closing line: 1 with no capture close enough to the start, 1 whose line was not quoted at the close, 1 quoted by fewer than 2 books at the close.',
      ),
    ).toBeOnTheScreen();
    expect(screen.getByText('Mean consensus 50.0%')).toBeOnTheScreen();
    expect(screen.getByText('Mean consensus: none')).toBeOnTheScreen();
    expect(screen.getAllByText(/Closing probability 48\.9%\. CLV \+0\.28%/).length).toBeGreaterThan(0);
  });

  it('loads older records', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);
    await fireEvent.press(await screen.findByRole('button', { name: 'Load older records' }));
    await waitFor(() => expect(screen.getAllByText('Iron Valley Forge at Harbor City Gulls')).toHaveLength(3));
    expect(screen.queryByRole('button', { name: 'Load older records' })).toBeNull();
    expect(sent().some((request) => request.path.includes('before=9'))).toBe(true);
  });

  it('reloads the records on pull-to-refresh and drops older pages loaded before it', async () => {
    const { fetchMock, sent } = installFetch();
    let refreshed = false;
    const newest = { ...page1, records: [named(record(12), 'Fixture Newest'), ...page1.records] };
    serveRoutes(fetchMock, { ...ROUTES, 'GET /v1/scorecards/value_flags/series/3/records?limit=50': () => jsonResponse(refreshed ? newest : page1) });
    await render(<ScorecardsScreen />);
    await fireEvent.press(await screen.findByRole('button', { name: 'Load older records' }));
    await waitFor(() => expect(screen.getAllByText('Iron Valley Forge at Harbor City Gulls')).toHaveLength(3));
    const firstPages = () => sent().filter((request) => request.path.endsWith('/records?limit=50')).length;
    expect(firstPages()).toBe(1);
    refreshed = true;
    await pullToRefresh();
    expect((await screen.findAllByText('Fixture Newest at Harbor City Gulls')).length).toBeGreaterThan(0);
    expect(firstPages()).toBe(2);
    // the older page from before the refresh is gone; the button offers it again
    expect(screen.getAllByText('Iron Valley Forge at Harbor City Gulls')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Load older records' })).toBeOnTheScreen();
  });

  it('starts a new series with no older pages of the previous one', async () => {
    const { fetchMock } = installFetch();
    let bumped = false;
    const next = { ...brief, id: 4, started_at: '2026-03-23T12:00:00Z' };
    const nextPage: ScorecardRecordPage = { ...page1, series_id: 4, next_before: null, records: [named(record(20), 'Fixture Series Four')] };
    serveRoutes(fetchMock, {
      ...ROUTES,
      'GET /v1/scorecards': () => jsonResponse(bumped ? { ...index, signals: [{ ...index.signals[0], series: [{ ...brief, current: false }, next] }] } : index),
      'GET /v1/scorecards/value_flags/series/4': { ...detail, series: next },
      'GET /v1/scorecards/value_flags/series/4/records?limit=50': nextPage,
    });
    await render(<ScorecardsScreen />);
    await fireEvent.press(await screen.findByRole('button', { name: 'Load older records' }));
    await waitFor(() => expect(screen.getAllByText('Iron Valley Forge at Harbor City Gulls')).toHaveLength(3));
    bumped = true;
    await pullToRefresh();
    expect((await screen.findAllByText('Fixture Series Four at Harbor City Gulls')).length).toBeGreaterThan(0);
    expect(screen.queryByText('Iron Valley Forge at Harbor City Gulls')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Load older records' })).toBeNull();
  });

  it('says so when there is no series yet', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/scorecards': { ...index, as_of: null, signals: [{ ...index.signals[0], series: [] }] } });
    await render(<ScorecardsScreen />);
    expect(await screen.findByText('No records yet')).toBeOnTheScreen();
  });

  it('shows the not-available sentence when the flag is off', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/scorecards': () => errorResponse(404, 'feature_disabled', 'off') });
    await render(<ScorecardsScreen />);
    expect(await screen.findByText(NOT_AVAILABLE)).toBeOnTheScreen();
  });

  it('shows the plan sentence on plan_required', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { 'GET /v1/scorecards': () => errorResponse(403, 'plan_required', 'Your plan does not include this feature') });
    await render(<ScorecardsScreen />);
    expect(await screen.findByText(PLAN_REQUIRED)).toBeOnTheScreen();
  });

  it('shows Quiet Mode wording and no figures or records when the answer is suppressed', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { ...ROUTES, 'GET /v1/scorecards/value_flags/series/3': () => jsonResponse({ ...detail, summary: null }) });
    await render(<ScorecardsScreen />);
    expect(await screen.findByText(QUIET)).toBeOnTheScreen();
    expect(screen.queryByText('Compared with the closing line')).toBeNull();
    expect(screen.queryByText('Records')).toBeNull();
    expect(screen.getByText('Fixture method text.')).toBeOnTheScreen();
    expect(sent().some((request) => request.path.includes('/records'))).toBe(false);
  });

  it('uses only plain wording', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, ROUTES);
    await render(<ScorecardsScreen />);
    await screen.findAllByText('Iron Valley Forge at Harbor City Gulls');
    const strings = screenStrings();
    expect(strings.length).toBeGreaterThan(10);
    for (const text of strings) for (const banned of [...BANNED_COPY, /!/, /\block(s|ed)?\b/i, /sure thing/i]) expect(text).not.toMatch(banned);
  });
});

describe('Tools entry', () => {
  it('offers scorecards only while the flag is on', async () => {
    installFetch();
    await render(
      <WithFlags flags={flagsAllOn}>
        <ToolsScreen />
      </WithFlags>,
    );
    await fireEvent.press(screen.getByRole('button', { name: 'Open scorecards' }));
    expect(router.push).toHaveBeenCalledWith('/scorecards');
  });

  it('is absent with the flag off', async () => {
    installFetch();
    await render(
      <WithFlags flags={{ ...flagsAllOn, open_scorecards: false }}>
        <ToolsScreen />
      </WithFlags>,
    );
    expect(screen.queryByRole('button', { name: 'Open scorecards' })).toBeNull();
  });
});

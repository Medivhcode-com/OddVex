import { act, fireEvent, render, screen } from '@testing-library/react-native';

import { setAuthToken } from '@/api/client';
import { CheckSlipScreen } from '@/screens/check-slip';
import { installFetch, jsonResponse } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { onPressOf } from '@/test/press';
import { fakeSession, WithSession } from '@/test/session';
import { combinedBooksText, costText, draftReady, placedAtFromText, type SlipCheck } from '@/utils/check-slip';
import { formatStart } from '@/utils/format';

const PRICE = { american: -110, decimal: 1.909091, implied_probability: 0.52381 };
const FAIR = { american: 100, decimal: 2, implied_probability: 0.5 };

const ANSWER = {
  data_mode: 'synthetic',
  source: 'text',
  pricing: 'current',
  priced_as_of: '2026-03-14T19:30:00Z',
  books: [],
  books_source: 'none',
  legs: [
    {
      position: 0,
      text: 'Port Sable Lanterns +5.5 -110 vs Emberton Cinders',
      status: 'priced',
      match: {
        event_id: 'evt_1',
        league: 'nba',
        event_label: 'Emberton Cinders at Port Sable Lanterns',
        start_time: '2026-03-15T00:00:00Z',
        market: 'spread',
        outcome_key: 'home',
        line: 5.5,
        selection: 'Port Sable Lanterns +5.5',
      },
      offered: PRICE,
      fair: { probability: 0.5, books_used: 4, price: FAIR },
      best_overall: { sportsbook: { id: 'northline', key: 'northline', name: 'Northline' }, line: 5.5, price: PRICE },
      cost_per_100: 4.55,
      as_of: '2026-03-14T19:30:00Z',
    },
    {
      position: 1,
      text: 'Gantries/Glaciers Over 5.5 -108',
      status: 'cannot_price',
      reason: 'same_game',
      reason_text: 'This leg is from the same game as another leg.',
      as_of: '2026-03-14T19:30:00Z',
    },
  ],
  combined: {
    status: 'cannot_price',
    reason: 'same_game',
    reason_text: 'Two or more legs may be from the same game. OddVex cannot price same-game legs yet.',
    legs_counted: 2,
  },
  ignored_lines: [],
  log_draft: null,
  log_draft_missing: ['stake', 'sportsbook'],
  method: 'm',
  caveat: 'Prices change. This is a comparison of prices, not advice.',
} as unknown as SlipCheck;

async function renderScreen(flags: Record<string, boolean>) {
  await render(
    <WithSession value={fakeSession()}>
      <WithFlags flags={flags}>
        <CheckSlipScreen />
      </WithFlags>
    </WithSession>,
  );
}

describe('CheckSlipScreen', () => {
  beforeEach(() => setAuthToken('token-1'));
  afterEach(() => setAuthToken(null));

  it('is unavailable while its flag is off', async () => {
    await renderScreen({});
    expect(screen.queryByLabelText('Slip')).toBeNull();
  });

  it('asks for the time placed only while the archive is on', async () => {
    await renderScreen({ check_my_bet: true });
    expect(screen.getByLabelText('Slip')).toBeTruthy();
    expect(screen.queryByLabelText('When did you place it?')).toBeNull();
    await screen.unmount();
    await renderScreen({ check_my_bet: true, snapshot_archive: true });
    expect(screen.getByLabelText('When did you place it?')).toBeTruthy();
  });

  it('sends the slip and shows the fair price with its books and time, and the reason of a leg it cannot price', async () => {
    const { fetchMock, sent } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(ANSWER));
    await renderScreen({ check_my_bet: true });
    await fireEvent.changeText(screen.getByLabelText('Slip'), ANSWER.legs[0].text);
    await act(async () => onPressOf(screen.getByRole('button', { name: 'Check slip' }))());
    expect(sent()[0]).toMatchObject({ method: 'POST', path: '/v1/check-my-bet', body: { text: ANSWER.legs[0].text } });
    expect(sent()[0].headers.authorization).toBe('Bearer token-1');
    expect(screen.getByText('Port Sable Lanterns +5.5')).toBeTruthy();
    expect(screen.getByText(/^Mean of 4 sportsbooks, as of /)).toBeTruthy();
    expect(screen.getByText('+$4.55 per $100 against the fair price')).toBeTruthy();
    expect(screen.getByText('This leg is from the same game as another leg.')).toBeTruthy();
    expect(screen.getByText('Two or more legs may be from the same game. OddVex cannot price same-game legs yet.')).toBeTruthy();
    expect(screen.getByText('To log this bet to your tracker, the slip needs the stake, the sportsbook.')).toBeTruthy();
    expect(screen.queryByText('Lines not read as legs')).toBeNull();
  });

  it('shows the combined fair price with the legs counted, the fewest books and its time', async () => {
    const answer = {
      ...ANSWER,
      combined: {
        status: 'priced',
        legs_counted: 2,
        fair: { probability: 0.25, price: FAIR, min_books_used: 3, as_of: '2026-03-14T19:05:00Z' },
        offered: PRICE,
        offered_source: 'product_of_legs',
        cost_per_100: 8.88,
      },
    } as unknown as SlipCheck;
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(answer));
    await renderScreen({ check_my_bet: true });
    await fireEvent.changeText(screen.getByLabelText('Slip'), ANSWER.legs[0].text);
    await act(async () => onPressOf(screen.getByRole('button', { name: 'Check slip' }))());
    expect(screen.getByText('Combined')).toBeTruthy();
    // The combined price's own time (fair.as_of), not the time the answer was priced as of.
    const caption = 'From 2 legs, each the mean of at least 3 sportsbooks, as of';
    expect(formatStart('2026-03-14T19:05:00Z')).not.toBe(formatStart(ANSWER.priced_as_of));
    expect(screen.getByText(`${caption} ${formatStart('2026-03-14T19:05:00Z')}`)).toBeTruthy();
    expect(screen.getByText('+$8.88 per $100 against the fair price')).toBeTruthy();
  });

  it('shows the lines not read as legs and why the legs read are not combined or logged', async () => {
    const reason = 'The slip shows a different number of legs than OddVex read, so it does not combine them. Check that every leg is on its own line.';
    const answer = {
      ...ANSWER,
      combined: { status: 'cannot_price', reason: 'legs_differ', reason_text: reason, legs_counted: 2 },
      ignored_lines: ['Parlay (3 legs)', 'To win $54.00'],
      log_draft_missing: ['all_legs'],
    } as unknown as SlipCheck;
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(answer));
    await renderScreen({ check_my_bet: true });
    await fireEvent.changeText(screen.getByLabelText('Slip'), ANSWER.legs[0].text);
    await act(async () => onPressOf(screen.getByRole('button', { name: 'Check slip' }))());
    expect(screen.getByText('Lines not read as legs')).toBeTruthy();
    expect(screen.getByText('\u2022 Parlay (3 legs)')).toBeTruthy();
    expect(screen.getByText('\u2022 To win $54.00')).toBeTruthy();
    expect(screen.getByText(reason)).toBeTruthy();
    expect(screen.getByText('To log this bet to your tracker, the slip needs every leg it lists, one per line.')).toBeTruthy();
  });
});

describe('check-slip helpers', () => {
  it('reads a typed local time and refuses anything else', () => {
    expect(placedAtFromText('')).toBeNull();
    expect(placedAtFromText('yesterday')).toBe('invalid');
    expect(placedAtFromText('2026-03-14 14:05')).toMatch(/^2026-03-1\dT\d\d:05:00\.000Z$/);
  });

  it('refuses a time that is not on the calendar instead of rolling it over', () => {
    for (const text of ['2026-02-31 10:00', '2026-02-29 10:00', '2026-13-01 10:00', '2026-04-31 10:00', '2026-03-14 24:00', '2026-03-14 10:60']) {
      expect(placedAtFromText(text)).toBe('invalid');
    }
    expect(placedAtFromText('2028-02-29 10:00')).toMatch(/^2028-(02-2[89]|03-01)T/);
  });

  it('prints the combined price\'s legs counted and fewest books as the API sent them', () => {
    const fair = { probability: 0.25, price: FAIR, min_books_used: 4, as_of: '2026-03-14T19:05:00Z' };
    const priced = { ...ANSWER, combined: { status: 'priced', legs_counted: 3, fair } } as unknown as SlipCheck;
    expect(combinedBooksText(priced)).toBe('From 3 legs, each the mean of at least 4 sportsbooks');
    expect(combinedBooksText(ANSWER)).toBeNull();
    expect(combinedBooksText({ ...ANSWER, combined: null } as unknown as SlipCheck)).toBeNull();
  });

  it('formats only what the API sent', () => {
    expect(costText(-2)).toBe('−$2.00 per $100 against the fair price');
    expect(costText(null)).toBeNull();
    expect(draftReady(ANSWER)).toBe(false);
  });
});

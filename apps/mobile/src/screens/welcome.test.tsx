/**
 * F14 Import-First Setup on mobile. "Nothing is saved without confirmation": before Save the screen sends only GETs,
 * the two sync POSTs and the proposal (which writes nothing), so a reused settings control that autosaves through
 * `PATCH /v1/me/profile` or `POST /v1/watchlist` fails here. Save sends exactly what is on or changed; Skip, and Save
 * with nothing to save, send nothing. After Save the session hears that the watchlist changed before the screen goes
 * to Games, so F04's Today refetches.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';

import { setAuthToken } from '@/api/client';
import { OddsFormatProvider } from '@/providers/odds-format';
import { ProfileProvider } from '@/providers/profile';
import { WelcomeScreen } from '@/screens/welcome';
import { installFetch, jsonResponse, type SentRequest } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { NOTHING_SET, OPTIONS } from '@/test/profile';
import { fakeSession, WithSession } from '@/test/session';
import { COPY, confirmBody, parseUnit } from '@/utils/onboarding';

const ON = { onboarding: true, profile_settings: true, today: true };

const PROVIDERS = [
  { key: 'mock', name: 'Mockingbird Sportsbook (mock)', description: 'Sample bets. No credentials are asked for.', is_mock: true, requires_credentials: false },
];
const CONNECTION = { id: 'conn_1', provider: 'mock', provider_name: 'Mockingbird Sportsbook (mock)', label: '', is_mock: true, status: 'active', bet_count: 0, created_at: '2026-03-14T19:30:00Z' };
const RUN = {
  id: 'run_1',
  connection_id: 'conn_1',
  status: 'succeeded',
  attempts: 1,
  fetched_count: 10,
  imported_count: 10,
  duplicate_count: 0,
  retryable: false,
  started_at: '2026-03-14T19:30:00Z',
};
const PROPOSAL = {
  data_mode: 'synthetic',
  as_of: '2026-03-14T19:30:00Z',
  source: 'bets',
  bets_considered: 10,
  state: { current: 'unknown', suggested: null, reason: 'not_derivable', reason_text: 'OddVex does not work out your state from your bets.' },
  books: [
    { key: 'northline', name: 'Northline', bets: 3 },
    { key: 'summit', name: 'Summit', bets: 1 },
  ],
  books_already_held: 0,
  books_more: 0,
  unmatched_sportsbooks: [],
  teams: [
    { team_id: 'team_nba_hct', name: 'Harbor City Tides', league: 'nba', bets: 2 },
    { team_id: 'team_nhl_frh', name: 'Frostholm Glaciers', league: 'nhl', bets: 1 },
  ],
  teams_already_watched: 0,
  teams_more: 14,
  unit_size: { amount: 22.5, sample_size: 10, reason: null, bets_from: '2026-02-21T16:30:00Z', bets_to: '2026-03-12T16:30:00Z', method: 'The middle stake.' },
};
const ENTITLEMENTS = { plan: 'free', preview: true, features: { onboarding: { enabled: true, limit: null } } };

function serve(overrides: Record<string, unknown> = {}) {
  const { fetchMock, sent } = installFetch();
  const routes: Record<string, unknown> = {
    'GET /v1/me/entitlements': ENTITLEMENTS,
    'GET /v1/sync/providers': PROVIDERS,
    'GET /v1/me/profile/options': OPTIONS,
    'GET /v1/me/profile': NOTHING_SET,
    'POST /v1/sync/connections': CONNECTION,
    'POST /v1/sync/connections/conn_1/sync': RUN,
    'POST /v1/me/onboarding/proposal': PROPOSAL,
    'POST /v1/me/onboarding/confirm': { profile: { ...NOTHING_SET, version: 1 }, watchlist: [] },
    ...overrides,
  };
  fetchMock.mockImplementation(async (url: string, init: { method: string }) => {
    const key = `${init.method} ${String(url).replace('http://localhost:8000', '')}`;
    if (!(key in routes)) throw new Error(`Unexpected request: ${key}`);
    return jsonResponse(routes[key]);
  });
  return sent;
}

const writes = (sent: SentRequest[]) => sent.filter((r) => r.method !== 'GET').map((r) => `${r.method} ${r.path}`);

async function renderWelcome(flags: Record<string, boolean> = ON) {
  const session = fakeSession();
  await render(
    <WithSession value={session}>
      <WithFlags flags={flags}>
        <OddsFormatProvider>
          <ProfileProvider>
            <WelcomeScreen />
          </ProfileProvider>
        </OddsFormatProvider>
      </WithFlags>
    </WithSession>,
  );
  return session;
}

async function toReview() {
  const connect = await screen.findByRole('button', { name: /Connect and import/ });
  await waitFor(() => expect(connect).not.toBeDisabled());
  await fireEvent.press(connect);
  await screen.findByText(COPY.reviewTitle);
}

beforeEach(() => {
  setAuthToken('token-1');
  jest.mocked(router.replace).mockClear();
});
afterEach(() => setAuthToken(null));

describe('WelcomeScreen', () => {
  it('shows nothing and returns to Games while its flag is off', async () => {
    const sent = serve();
    await renderWelcome({ profile_settings: true });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(screen.queryByText(COPY.connectTitle)).toBeNull();
    expect(sent().filter((r) => r.path.includes('onboarding') || r.path.includes('sync'))).toEqual([]);
  });

  it('returns to Games when the account may not use it', async () => {
    serve({ 'GET /v1/me/entitlements': { ...ENTITLEMENTS, features: {} } });
    await renderWelcome();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    expect(screen.queryByText(COPY.connectTitle)).toBeNull();
  });

  it('sends no write before Save, then exactly what is on or changed', async () => {
    const sent = serve();
    const session = await renderWelcome();
    await toReview();
    expect(writes(sent())).toEqual(['POST /v1/sync/connections', 'POST /v1/sync/connections/conn_1/sync', 'POST /v1/me/onboarding/proposal']);
    expect(screen.getByText(/From your last 10 bets, placed between Feb 21 and Mar 12\./)).toBeOnTheScreen();
    expect(screen.getByText('Also in your bets: 14 more teams.')).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('switch', { name: 'Frostholm Glaciers (NHL)' }));
    await fireEvent.press(screen.getByRole('switch', { name: 'Summit' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Change state' }));
    await fireEvent.press(screen.getByRole('radio', { name: 'Your state: New Jersey' }));
    // Still nothing written: the review form has no autosave.
    expect(writes(sent())).toHaveLength(3);

    await fireEvent.press(screen.getByRole('button', { name: COPY.save }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith('/'));
    const confirm = sent().filter((r) => r.path === '/v1/me/onboarding/confirm');
    expect(confirm.map((r) => r.body)).toEqual([
      { profile: { state: 'NJ', unit_size: 22.5 }, books_add: ['northline'], watchlist: [{ kind: 'team', ref_id: 'team_nba_hct' }] },
    ]);
    expect(writes(sent()).filter((w) => w.includes('/v1/me/profile') || w.includes('/v1/watchlist'))).toEqual([]);
    expect(session.changed).toHaveBeenCalledWith('watchlist');
    expect(jest.mocked(session.changed).mock.invocationCallOrder[0]).toBeLessThan(jest.mocked(router.replace).mock.invocationCallOrder[0]);
  });

  it('Skip sends nothing', async () => {
    const sent = serve();
    await renderWelcome();
    await fireEvent.press(await screen.findByRole('button', { name: COPY.skip }));
    expect(router.replace).toHaveBeenCalledWith('/');
    expect(writes(sent())).toEqual([]);
  });

  it('names Today on the Save button only while the today flag is on', async () => {
    serve();
    await renderWelcome({ onboarding: true, profile_settings: true });
    await toReview();
    expect(screen.getByRole('button', { name: COPY.saveOnly })).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Save and go to Today' })).toBeNull();
  });

  it('refuses a fraction of a cent before any request, as the API does', async () => {
    const sent = serve();
    await renderWelcome();
    await toReview();
    await fireEvent.changeText(screen.getByLabelText(COPY.unitLabel), '0.004');
    await fireEvent.press(screen.getByRole('button', { name: COPY.save }));
    expect(await screen.findByText('Enter an amount in dollars and cents, like 25 or 22.50.')).toBeOnTheScreen();
    expect(writes(sent())).toHaveLength(3);
    expect(router.replace).not.toHaveBeenCalled();
    expect(parseUnit('22.5')).toEqual({ value: 22.5 });
    expect(parseUnit('1e3')).toEqual({ error: 'Enter an amount in dollars and cents, like 25 or 22.50.' });
    // Commas only as thousands separators: '1,2,3' is not 123.
    for (const text of ['1,2,3', '12,50', ',250', '1,250,', '22$']) {
      expect(parseUnit(text)).toEqual({ error: 'Enter an amount in dollars and cents, like 25 or 22.50.' });
    }
    expect(parseUnit('$1,250.50')).toEqual({ value: 1250.5 });
    expect(parseUnit('1,000,000')).toEqual({ value: 1_000_000 });
    expect(confirmBody({ state: 'unknown', books: [], teams: [], unit: '25' }, NOTHING_SET)).toEqual({ body: { profile: { unit_size: 25 } } });
  });

  it('says what Save stores: what is shown on or filled in, and an empty stake clears a saved one', async () => {
    serve();
    await renderWelcome();
    await toReview();
    expect(screen.getByText('Turn off anything you do not want. Only what is shown on or filled in here is saved.')).toBeOnTheScreen();
    expect(COPY.unitEmpty).toBe('Leave it empty to save no usual stake. An empty field clears one already saved.');
  });

  it('Save with nothing on or changed sends no request and goes to Games', async () => {
    const sent = serve();
    await renderWelcome();
    await toReview();
    for (const name of ['Northline', 'Summit', 'Harbor City Tides (NBA)', 'Frostholm Glaciers (NHL)']) {
      await fireEvent.press(screen.getByRole('switch', { name }));
    }
    await fireEvent.changeText(screen.getByLabelText(COPY.unitLabel), '');
    await fireEvent.press(screen.getByRole('button', { name: COPY.save }));
    expect(router.replace).toHaveBeenCalledWith('/');
    expect(writes(sent())).toHaveLength(3);
  });

  it('reads one pasted slip without connecting anything', async () => {
    const sent = serve({ 'POST /v1/me/onboarding/proposal': { ...PROPOSAL, source: 'slip', unit_size: { ...PROPOSAL.unit_size, sample_size: 1, bets_from: null, bets_to: null } } });
    await renderWelcome();
    await fireEvent.changeText(await screen.findByLabelText('Bet slip'), 'Harbor City Tides ML -135');
    const read = screen.getByRole('button', { name: COPY.pasteAction });
    await waitFor(() => expect(read).not.toBeDisabled());
    await fireEvent.press(read);
    await screen.findByText(COPY.reviewTitle);
    expect(writes(sent())).toEqual(['POST /v1/me/onboarding/proposal']);
    expect(sent().find((r) => r.path === '/v1/me/onboarding/proposal')?.body).toEqual({ source: 'slip', text: 'Harbor City Tides ML -135' });
    expect(screen.getByText(/From 1 bet slip\./)).toBeOnTheScreen();
  });
});

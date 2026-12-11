import { act, render, screen } from '@testing-library/react-native';

import { setAuthToken } from '@/api/client';
import { GamesScreen } from '@/screens/games';
import { installFetch, jsonResponse } from '@/test/api';
import { emptyToday, flagsAllOn } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';

/** Answers by path; the screen's own requests only. */
function serve() {
  const { fetchMock, sent } = installFetch();
  fetchMock.mockImplementation(async (url: string) => {
    const path = String(url).replace('http://localhost:8000', '').split('?')[0];
    if (path === '/v1/me/today') return jsonResponse(emptyToday);
    if (path === '/v1/watchlist') return jsonResponse({ items: [] });
    if (path === '/v1/leagues' || path === '/v1/events' || path === '/v1/watchlist/events') return jsonResponse([]);
    return jsonResponse({});
  });
  return () => sent().map((request) => request.path.split('?')[0]);
}

beforeEach(() => setAuthToken('token-1'));
afterEach(() => setAuthToken(null));

describe('Games with Today (F04)', () => {
  it('while the flag is off shows "Your watchlist" as before and never asks for Today', async () => {
    const paths = serve();
    await render(
      <WithFlags flags={{ ...flagsAllOn, today: false }}>
        <WithSession value={fakeSession()}>
          <GamesScreen />
        </WithSession>
      </WithFlags>,
    );
    await act(async () => {});
    expect(screen.getByRole('header', { name: 'Your watchlist' })).toBeOnTheScreen();
    expect(screen.queryByRole('header', { name: 'Today' })).toBeNull();
    expect(paths()).not.toContain('/v1/me/today');
    expect(paths()).toContain('/v1/watchlist/events');
  });

  it('while the flag is on shows Today in place of the watchlist games', async () => {
    const paths = serve();
    await render(
      <WithFlags flags={{ ...flagsAllOn, today: true }}>
        <WithSession value={fakeSession()}>
          <GamesScreen />
        </WithSession>
      </WithFlags>,
    );
    await act(async () => {});
    expect(await screen.findByText('Nothing needs your attention right now.')).toBeOnTheScreen();
    expect(screen.getByRole('header', { name: 'Today' })).toBeOnTheScreen();
    expect(screen.queryByRole('header', { name: 'Your watchlist' })).toBeNull();
    expect(paths()).toContain('/v1/me/today');
    expect(paths()).not.toContain('/v1/watchlist/events');
  });

  it('signed out asks for neither', async () => {
    const paths = serve();
    await render(
      <WithFlags flags={{ ...flagsAllOn, today: true }}>
        <WithSession value={fakeSession({ user: null })}>
          <GamesScreen />
        </WithSession>
      </WithFlags>,
    );
    await act(async () => {});
    expect(paths()).not.toContain('/v1/me/today');
    expect(screen.queryByRole('header', { name: 'Today' })).toBeNull();
  });
});

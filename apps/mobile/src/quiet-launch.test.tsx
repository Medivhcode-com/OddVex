/**
 * Quiet Mode (F11) at app launch, with the real providers and the real games route. The root stack mounts the first tab
 * before the session provider has read the saved session, and that screen's effects run before the provider's. Its
 * first market request must still carry the token, so the API's suppression hook (P0.6) knows a quiet user is asking,
 * and no price may render while the user is quiet: whether the flags answer late or not at all.
 */
import { act, render, screen, waitFor } from '@testing-library/react-native';

import GamesRoute from '@/app/(tabs)/(games)/index';
import { setAuthToken } from '@/api/client';
import { FlagsProvider } from '@/providers/flags';
import { QuietProvider } from '@/providers/quiet';
import { SessionProvider } from '@/providers/session';
import { clearSession, saveSession } from '@/session/store';
import { errorResponse, installFetch, jsonResponse } from '@/test/api';
import { liveEvent, user } from '@/test/fixtures';
import { QUIET_OWN } from '@/test/quiet';

afterEach(async () => {
  setAuthToken(null);
  await clearSession();
});

const TEAM = new RegExp(liveEvent.home_team.name);

/**
 * A quiet user's saved session, and an API that answers the events list in full only to an anonymous viewer (to a
 * signed-in quiet user the hook withholds the market, here an empty list). The flags answer when `releaseFlags` is
 * called, with `flags` (or the error response given).
 */
async function launch(flags: () => unknown) {
  await saveSession({ access_token: 'tok', token_type: 'bearer', expires_in: 3600, user } as never);
  setAuthToken(null);
  const { fetchMock } = installFetch();
  let releaseFlags: () => void = () => {};
  const flagsAnswer = new Promise<void>((resolve) => {
    releaseFlags = resolve;
  });
  const log: string[] = [];
  fetchMock.mockImplementation(async (url: string, init: { method: string; headers: Record<string, string> }) => {
    const path = String(url).replace('http://localhost:8000', '');
    const authed = Boolean(init.headers?.authorization);
    log.push(`${init.method} ${path} auth=${authed}`);
    if (path.startsWith('/v1/flags')) {
      await flagsAnswer;
      return flags();
    }
    if (path === '/v1/me') return jsonResponse(user);
    if (path === '/v1/me/quiet') return jsonResponse(QUIET_OWN);
    if (path.startsWith('/v1/events')) return jsonResponse(authed ? [] : [liveEvent]);
    return jsonResponse([]);
  });
  await render(
    <SessionProvider>
      <FlagsProvider>
        <QuietProvider>
          <GamesRoute />
        </QuietProvider>
      </FlagsProvider>
    </SessionProvider>,
  );
  // Let the first answers arrive one tick at a time, checking the screen after each.
  let teamSeen = false;
  for (let i = 0; i < 8; i += 1) {
    await act(async () => {
      await Promise.resolve();
    });
    teamSeen ||= screen.queryAllByText(TEAM).length > 0;
  }
  return { log, releaseFlags, teamSeen: () => teamSeen || screen.queryAllByText(TEAM).length > 0 };
}

it('sends the first market request with the token and shows no price while the flags are still loading', async () => {
  const run = await launch(() => jsonResponse({ flags: { quiet_mode: true } }));
  const events = run.log.filter((line) => line.startsWith('GET /v1/events'));
  expect(events.length).toBeGreaterThan(0);
  expect(events.every((line) => line.endsWith('auth=true'))).toBe(true);
  expect(run.teamSeen()).toBe(false);

  await act(async () => run.releaseFlags());
  await waitFor(() => expect(screen.getByTestId('quiet-screen')).toBeOnTheScreen());
  expect(run.teamSeen()).toBe(false);
  expect(run.log.filter((line) => line.startsWith('GET /v1/events')).every((line) => line.endsWith('auth=true'))).toBe(true);
});

it('shows no price when the flags read fails, because every market request carried the token', async () => {
  const run = await launch(() => errorResponse(503, 'unavailable', 'down'));
  await act(async () => run.releaseFlags());
  await act(async () => {
    await Promise.resolve();
  });
  const events = run.log.filter((line) => line.startsWith('GET /v1/events'));
  expect(events.length).toBeGreaterThan(0);
  expect(events.every((line) => line.endsWith('auth=true'))).toBe(true);
  expect(run.teamSeen()).toBe(false);
});

it('still sends a signed-out launch anonymous, once the saved session is known to be empty', async () => {
  await clearSession();
  const { fetchMock, sent } = installFetch();
  fetchMock.mockImplementation(async (url: string) => {
    const path = String(url).replace('http://localhost:8000', '');
    if (path.startsWith('/v1/flags')) return jsonResponse({ flags: { quiet_mode: true } });
    if (path.startsWith('/v1/events')) return jsonResponse([liveEvent]);
    return jsonResponse([]);
  });
  await render(
    <SessionProvider>
      <FlagsProvider>
        <QuietProvider>
          <GamesRoute />
        </QuietProvider>
      </FlagsProvider>
    </SessionProvider>,
  );
  await waitFor(() => expect(screen.getAllByText(TEAM).length).toBeGreaterThan(0));
  const events = sent().filter((request) => request.path.startsWith('/v1/events'));
  expect(events.length).toBeGreaterThan(0);
  expect(events.every((request) => !request.headers.authorization)).toBe(true);
  expect(sent().some((request) => request.path === '/v1/me/quiet')).toBe(false);
});

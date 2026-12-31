/**
 * F11, the "Done when" line on mobile, and the walker over every route: with Quiet Mode on, no opportunity screen renders.
 *
 * Every route file under `src/app` (the layouts aside) must be classified in `QUIET_ROUTES`. A hidden route wraps its
 * screen in `<QuietGate>`: rendered with Quiet Mode on it shows the paused screen and its screen never mounts (so it
 * fetches nothing); with Quiet Mode off it shows the screen; while the first read is under way it shows the loading
 * indicator. A kept route (records, account controls, support) renders its screen whatever Quiet Mode says. The screen
 * modules are replaced by stubs that render their own name, so a mounted screen is visible here.
 */
import { render, screen } from '@testing-library/react-native';
import type { ComponentType } from 'react';
import { Text } from 'react-native';

import { Screen } from '@/components/screen';
import { QuietScreen } from '@/components/quiet-screen';
import { QUIET_OFF, QUIET_OWN, QUIET_PLAN, quietValue, WithQuiet } from '@/test/quiet';
import { QUIET_ROUTES } from '@/utils/quiet';

jest.mock('@/screens/analytics', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/analytics')));
jest.mock('@/screens/assistant', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/assistant')));
jest.mock('@/screens/auth', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/auth')));
jest.mock('@/screens/check-slip', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/check-slip')));
jest.mock('@/screens/community-feed', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-feed')));
jest.mock('@/screens/community-guidelines', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-guidelines')));
jest.mock('@/screens/community-leaderboard', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-leaderboard')));
jest.mock('@/screens/community-pick', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-pick')));
jest.mock('@/screens/community-profile', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-profile')));
jest.mock('@/screens/community-profile-edit', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/community-profile-edit')));
jest.mock('@/screens/email-flows', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/email-flows')));
jest.mock('@/screens/game-detail', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/game-detail')));
jest.mock('@/screens/games', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/games')));
jest.mock('@/screens/leak-report', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/leak-report')));
jest.mock('@/screens/log-bet', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/log-bet')));
jest.mock('@/screens/notifications', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/notifications')));
jest.mock('@/screens/prop-analyzer', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/prop-analyzer')));
jest.mock('@/screens/props', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/props')));
jest.mock('@/screens/records', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/records')));
jest.mock('@/screens/scorecards', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/scorecards')));
jest.mock('@/screens/search', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/search')));
jest.mock('@/screens/settings', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/settings')));
jest.mock('@/screens/sync-inbox', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/sync-inbox')));
jest.mock('@/screens/tags', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/tags')));
jest.mock('@/screens/tools', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/tools')));
jest.mock('@/screens/tracker', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/tracker')));
jest.mock('@/screens/value', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/value')));
jest.mock('@/screens/welcome', () => jest.requireActual<typeof import('@/test/quiet')>('@/test/quiet').stubScreens(jest.requireActual('@/screens/welcome')));

type Dirent = { name: string; isDirectory(): boolean };
type Fs = { readdirSync(path: string, options: { withFileTypes: true }): Dirent[]; readFileSync(path: string, encoding: 'utf8'): string };
const { readdirSync, readFileSync } = jest.requireActual<Fs>('fs');
const path = jest.requireActual<{ join(...parts: string[]): string; relative(from: string, to: string): string; sep: string }>('path');

declare const __dirname: string;
const APP_DIR = path.join(__dirname, 'app');

function* routeFiles(dir: string): Generator<string> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* routeFiles(full);
    else if (/\.(tsx|ts)$/.test(entry.name) && !/^_layout\./.test(entry.name)) yield full;
  }
}

const ROUTES = [...routeFiles(APP_DIR)].map((file) => ({
  file,
  key: path.relative(APP_DIR, file).split(path.sep).join('/').replace(/\.(tsx|ts)$/, ''),
}));
const hidden = ROUTES.filter((r) => QUIET_ROUTES[r.key]?.kind === 'hidden');
const kept = ROUTES.filter((r) => QUIET_ROUTES[r.key]?.kind === 'kept');

function routeComponent(file: string): ComponentType {
  return jest.requireActual<{ default: ComponentType }>(file).default;
}

/** The stub screens on the screen, by name. */
const mountedScreens = () => screen.queryAllByTestId(/^screen-/).map((node) => node.props.testID as string);

describe('the Quiet Mode route list', () => {
  it('finds the routes', () => {
    expect(ROUTES.length).toBeGreaterThan(20);
    expect(ROUTES.map((r) => r.key)).toContain('(tabs)/(games)/index');
  });

  it('classifies every route file, and lists no route that does not exist', () => {
    expect(ROUTES.map((r) => r.key).sort()).toEqual(Object.keys(QUIET_ROUTES).sort());
  });

  it('wraps every hidden route in the gate, and no kept route', () => {
    expect(hidden.length).toBe(9);
    for (const { file, key } of hidden) expect([key, readFileSync(file, 'utf8').includes('<QuietGate>')]).toEqual([key, true]);
    for (const { file, key } of kept) expect([key, readFileSync(file, 'utf8').includes('QuietGate')]).toEqual([key, false]);
  });
});

describe('with Quiet Mode on, no opportunity screen renders', () => {
  it.each(hidden.map((r) => [r.key, r.file]))('%s shows the paused screen and does not mount its screen', async (_key, file) => {
    const Route = routeComponent(file);
    for (const quiet of [QUIET_OWN, QUIET_PLAN]) {
      await render(
        <WithQuiet value={quietValue(quiet)}>
          <Route />
        </WithQuiet>,
      );
      expect(screen.getByTestId('quiet-screen')).toBeOnTheScreen();
      expect(screen.getByText('Paused during Quiet Mode')).toBeOnTheScreen();
      expect(mountedScreens()).toEqual([]);
      expect(screen.queryByTestId('quiet-banner')).toBeNull();
    }
  });

  it.each(hidden.map((r) => [r.key, r.file]))('%s shows its screen while Quiet Mode is off, and nothing while it loads', async (_key, file) => {
    const Route = routeComponent(file);
    for (const value of [quietValue(null), quietValue(QUIET_OFF), quietValue(null, { status: 'error' })]) {
      await render(
        <WithQuiet value={value}>
          <Route />
        </WithQuiet>,
      );
      expect(mountedScreens()).toHaveLength(1);
      expect(screen.queryByTestId('quiet-screen')).toBeNull();
    }
    await render(
      <WithQuiet value={quietValue(null, { status: 'loading' })}>
        <Route />
      </WithQuiet>,
    );
    expect(screen.getByLabelText('Checking Quiet Mode')).toBeOnTheScreen();
    expect(mountedScreens()).toEqual([]);
  });

  it.each(kept.map((r) => [r.key, r.file]))('%s stays reachable', async (_key, file) => {
    const Route = routeComponent(file);
    await render(
      <WithQuiet value={quietValue(QUIET_OWN)}>
        <Route />
      </WithQuiet>,
    );
    expect(mountedScreens()).toHaveLength(1);
    expect(screen.queryByTestId('quiet-screen')).toBeNull();
  });
});

describe('the banner on every kept screen', () => {
  it('is at the top of every screen body while Quiet Mode is on, and nowhere while it is off', async () => {
    await render(
      <WithQuiet value={quietValue(QUIET_OWN)}>
        <Screen>
          <Text>Body</Text>
        </Screen>
      </WithQuiet>,
    );
    expect(screen.getByTestId('quiet-banner')).toBeOnTheScreen();
    await render(
      <WithQuiet value={quietValue(QUIET_OFF)}>
        <Screen>
          <Text>Body</Text>
        </Screen>
      </WithQuiet>,
    );
    expect(screen.queryByTestId('quiet-banner')).toBeNull();
  });

  it('is not repeated on the paused screen, which offers End Quiet Mode itself', async () => {
    await render(
      <WithQuiet value={quietValue(QUIET_OWN)}>
        <QuietScreen />
      </WithQuiet>,
    );
    expect(screen.queryByTestId('quiet-banner')).toBeNull();
    expect(screen.getByRole('button', { name: 'End Quiet Mode' })).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Your bets' })).toBeOnTheScreen();
  });
});

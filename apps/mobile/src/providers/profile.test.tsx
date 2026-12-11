/**
 * P0.4, the "Done when" line on mobile: a change on one client appears on the other.
 *
 * The API is replaced by an in-memory fake server holding one profile document, the way the real server holds one row
 * per account. It is the only thing the "devices" in these tests share. Nothing waits on a clock.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { AppState, Pressable, Text, View } from 'react-native';

import { getEventOdds, setAuthToken } from '@/api/client';
import type { Profile } from '@/api/types';
import { useResource } from '@/hooks/use-resource';
import { useDollarView } from '@/providers/dollar-view';
import { ODDS_FORMAT_KEY, OddsFormatProvider, useOddsFormat } from '@/providers/odds-format';
import { ProfileProvider, useClearMode, useProfile } from '@/providers/profile';
import { errorResponse } from '@/test/api';
import { flagsAllOn } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { fakeServer, NOTHING_SET, PRICE } from '@/test/profile';
import { fakeSession, WithSession } from '@/test/session';
import { formatPrice } from '@/utils/format';

function Probe({ name }: { name: string }) {
  const { format, setFormat, available } = useOddsFormat();
  const profile = useProfile();
  const doc = profile.profile;
  return (
    <View>
      <Text testID={`${name}-shown`}>
        {[format, formatPrice(PRICE, format), doc?.state ?? '-', String(doc?.quiet.on ?? '-'), doc?.plan_mode ?? '-', `v${doc?.version ?? '-'}`, available ? 'available' : 'unavailable'].join('|')}
      </Text>
      <Pressable accessibilityRole="button" accessibilityLabel={`${name} implied`} onPress={() => setFormat('implied_probability')} />
      <Pressable accessibilityRole="button" accessibilityLabel={`${name} decimal`} onPress={() => setFormat('decimal')} />
      <Pressable accessibilityRole="button" accessibilityLabel={`${name} state PA`} onPress={() => profile.update({ state: 'PA' })} />
      {profile.saveError ? <Text>{profile.saveError}</Text> : null}
    </View>
  );
}

/** F08: what `useClearMode` and `useTheme` read. */
function ClearProbe() {
  return <Text testID="clear">{useClearMode() ? 'clear' : 'standard'}</Text>;
}

/** One device: its own odds-format store and its own profile provider. */
function Device({
  name,
  flags = { ...flagsAllOn, profile_settings: true },
  signedIn = true,
  children,
}: {
  name: string;
  flags?: Record<string, boolean>;
  signedIn?: boolean;
  children?: ReactNode;
}) {
  return (
    <WithSession value={fakeSession(signedIn ? {} : { user: null })}>
      <WithFlags flags={flags}>
        <OddsFormatProvider>
          <ProfileProvider>
            <Probe name={name} />
            {children}
          </ProfileProvider>
        </OddsFormatProvider>
      </WithFlags>
    </WithSession>
  );
}

const shown = (name: string) => screen.getByTestId(`${name}-shown`).props.children as string;

function foreground() {
  const listeners = jest.mocked(AppState.addEventListener).mock.calls.map(([, listener]) => listener);
  for (const listener of listeners) listener('active');
}

beforeEach(async () => {
  await AsyncStorage.clear();
  setAuthToken('token-a');
  jest.spyOn(AppState, 'addEventListener');
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('ProfileProvider: a change on one client appears on the other', () => {
  it('shows a change made on another client when the app returns to the foreground', async () => {
    const { server, profileCalls } = fakeServer({ ...NOTHING_SET, version: 3, odds_format: 'american' });
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v3|available'));

    // Another client's PATCH, and a quiet and Plan Mode written on the server (F11, F23).
    server.doc = {
      ...server.doc,
      version: 4,
      odds_format: 'decimal',
      state: 'NJ',
      quiet: { on: true, source: 'user', since: '2026-03-14T19:30:00Z', until: null },
      plan_mode: 'on',
    };
    expect(shown('phone')).toBe('american|−110|unknown|false|off|v3|available');
    await act(async () => foreground());
    await waitFor(() => expect(shown('phone')).toBe('decimal|1.91|NJ|true|on|v4|available'));
    expect(profileCalls('GET')).toHaveLength(2);
  });

  it('F08: Clear Mode switched on another client shows here on the next foreground, and off again', async () => {
    const { server } = fakeServer({ ...NOTHING_SET, version: 3 });
    await render(
      <Device name="phone">
        <ClearProbe />
      </Device>,
    );
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v3|available'));
    expect(screen.getByTestId('clear').props.children).toBe('standard');

    server.doc = { ...server.doc, version: 4, display_mode: 'clear' };
    await act(async () => foreground());
    await waitFor(() => expect(screen.getByTestId('clear').props.children).toBe('clear'));

    // The flag switched off on the server: it answers `standard` for the stored Clear Mode, and the phone follows.
    server.doc = { ...server.doc, display_mode: 'standard' };
    await act(async () => foreground());
    await waitFor(() => expect(screen.getByTestId('clear').props.children).toBe('standard'));
  });

  it('sends a change, and a second device reads it', async () => {
    const { profileCalls } = fakeServer({ ...NOTHING_SET, version: 1 });
    const view = await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v1|available'));

    await fireEvent.press(screen.getByRole('button', { name: 'phone implied' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ odds_format: 'implied_probability' }]);
    await waitFor(() => expect(shown('phone')).toBe('implied_probability|50.0%|unknown|false|off|v2|available'));

    // A second device, with its own store, reads the server.
    await view.rerender(
      <>
        <Device name="phone" />
        <Device name="tablet" />
      </>,
    );
    await waitFor(() => expect(shown('tablet')).toBe('implied_probability|50.0%|unknown|false|off|v2|available'));
  });
});

/** One screen of the odds: what Dollar View says, and the odds request it makes (F06). */
function DollarProbe() {
  const dollarView = useDollarView();
  useResource('odds:e1', (signal) => getEventOdds('e1', 'moneyline', signal));
  return <Text testID="dollar-view">{dollarView ? 'on' : 'off'}</Text>;
}

describe('ProfileProvider: Dollar View (F06)', () => {
  it('shows Dollar View set on another client when the app returns to the foreground, and asks for the amounts', async () => {
    const { server, sent } = fakeServer({ ...NOTHING_SET, version: 2, dollar_view: false });
    const oddsCalls = () => sent().filter((r) => r.path.startsWith('/v1/events/e1/odds')).map((r) => r.path);
    await render(
      <WithSession value={fakeSession()}>
        <WithFlags flags={{ ...flagsAllOn, profile_settings: true }}>
          <OddsFormatProvider>
            <ProfileProvider>
              <DollarProbe />
            </ProfileProvider>
          </OddsFormatProvider>
        </WithFlags>
      </WithSession>,
    );
    await waitFor(() => expect(oddsCalls().length).toBeGreaterThan(0));
    expect(screen.getByTestId('dollar-view').props.children).toBe('off');
    expect(oddsCalls().every((path) => !path.includes('dollar_view'))).toBe(true);

    // The web turns it on.
    server.doc = { ...server.doc, version: 3, dollar_view: true };
    await act(async () => foreground());
    await waitFor(() => expect(screen.getByTestId('dollar-view').props.children).toBe('on'));
    // The screen loads again, this time asking for the amounts.
    await waitFor(() => expect(oddsCalls().at(-1)).toBe('/v1/events/e1/odds?market=moneyline&dollar_view=true'));

    server.doc = { ...server.doc, version: 4, dollar_view: false };
    await act(async () => foreground());
    await waitFor(() => expect(screen.getByTestId('dollar-view').props.children).toBe('off'));
    await waitFor(() => expect(oddsCalls().at(-1)).toBe('/v1/events/e1/odds?market=moneyline'));
  });
});

describe('ProfileProvider: off is off', () => {
  it('makes no profile call with the flag off, and narrows a stored implied % to American', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'implied_probability');
    const { fetchMock } = fakeServer();
    await render(<Device name="phone" flags={flagsAllOn} />);
    await waitFor(async () => expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('implied_probability'));
    expect(shown('phone')).toBe('american|−110|-|-|-|v-|available');
    await act(async () => foreground());
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('makes no profile call when nobody is signed in, and keeps the choice on the device', async () => {
    const { fetchMock } = fakeServer();
    await render(<Device name="phone" signedIn={false} />);
    await fireEvent.press(screen.getByRole('button', { name: 'phone implied' }));
    expect(shown('phone')).toBe('implied_probability|50.0%|-|-|-|v-|available');
    await waitFor(async () => expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('implied_probability'));
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('ProfileProvider: which value is shown', () => {
  it('keeps the device choice while the account has set nothing, and sends the first explicit choice', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'decimal');
    const { profileCalls } = fakeServer(NOTHING_SET);
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('decimal|1.91|unknown|false|off|v0|available'));
    expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('decimal');
    expect(profileCalls('PATCH')).toHaveLength(0);

    await fireEvent.press(screen.getByRole('button', { name: 'phone implied' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ odds_format: 'implied_probability' }]);
    await waitFor(() => expect(shown('phone')).toBe('implied_probability|50.0%|unknown|false|off|v1|available'));
  });

  it('keeps the device format and store when another setting is saved while the account holds no format', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'decimal');
    const { server, profileCalls } = fakeServer(NOTHING_SET);
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('decimal|1.91|unknown|false|off|v0|available'));

    // Saving only the state creates the account's row (version 1) with no odds format.
    await fireEvent.press(screen.getByRole('button', { name: 'phone state PA' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ state: 'PA' }]);
    await waitFor(() => expect(shown('phone')).toBe('decimal|1.91|PA|false|off|v1|available'));
    expect(server.doc.odds_format).toBeNull();
    await act(async () => foreground());
    await waitFor(() => expect(profileCalls('GET')).toHaveLength(2));
    expect(shown('phone')).toBe('decimal|1.91|PA|false|off|v1|available');
    expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('decimal');
  });

  it('keeps the device format and store when a quiet written on the server creates the row', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'implied_probability');
    const { server, profileCalls } = fakeServer(NOTHING_SET);
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('implied_probability|50.0%|unknown|false|off|v0|available'));

    // F23 starts a plan's quiet on the server: the row exists now, at version 1, and holds no format.
    server.doc = { ...server.doc, version: 1, quiet: { on: true, source: 'plan', since: '2026-03-14T19:30:00Z', until: null } };
    await act(async () => foreground());
    await waitFor(() => expect(shown('phone')).toBe('implied_probability|50.0%|unknown|true|off|v1|available'));
    expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('implied_probability');
    expect(profileCalls('PATCH')).toHaveLength(0);
  });

  it('once the account holds a choice, shows it and keeps the device store equal to it', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'decimal');
    fakeServer({ ...NOTHING_SET, version: 2, odds_format: 'implied_probability' });
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('implied_probability|50.0%|unknown|false|off|v2|available'));
    await waitFor(async () => expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('implied_probability'));
  });

  it('turns the format choice off when the profile cannot be loaded, and shows the device value', async () => {
    await AsyncStorage.setItem(ODDS_FORMAT_KEY, 'decimal');
    const { server, profileCalls } = fakeServer();
    server.failNext = () => errorResponse(500, 'server_error', 'Something went wrong');
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('decimal|1.91|-|-|-|v-|unavailable'));
    await fireEvent.press(screen.getByRole('button', { name: 'phone implied' }));
    expect(profileCalls('PATCH')).toHaveLength(0);
    expect(await AsyncStorage.getItem(ODDS_FORMAT_KEY)).toBe('decimal');
  });

  it('puts the server value back and says so when a change is refused', async () => {
    const { server } = fakeServer({ ...NOTHING_SET, version: 5, odds_format: 'american' });
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v5|available'));
    let answer: (response: unknown) => void = () => {};
    server.failNext = () => new Promise((resolve) => (answer = resolve));
    await fireEvent.press(screen.getByRole('button', { name: 'phone decimal' }));
    // Shown at once while the change is on its way.
    expect(shown('phone')).toBe('decimal|1.91|unknown|false|off|v5|available');
    await act(async () => answer(errorResponse(500, 'server_error', 'Something went wrong')));
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v5|available'));
    expect(screen.getByText('Something went wrong')).toBeOnTheScreen();
  });

  it('reads a value a later build added as the default, and never sends it back', async () => {
    const { profileCalls } = fakeServer({
      ...NOTHING_SET,
      version: 7,
      odds_format: 'fractional' as Profile['odds_format'],
      display_mode: 'clear' as Profile['display_mode'],
    });
    await render(<Device name="phone" />);
    await waitFor(() => expect(shown('phone')).toBe('american|−110|unknown|false|off|v7|available'));
    expect(profileCalls('PATCH')).toHaveLength(0);
  });
});

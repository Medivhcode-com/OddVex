/**
 * The profile panel and the odds format on the Settings screen (P0.4). Each control sends only its own field, Settings
 * reads the profile again each time it comes into focus, and the format cannot be changed while the profile could not
 * be loaded.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import type { EffectCallback } from 'react';

import { setAuthToken } from '@/api/client';
import {
  CLEAR_MODE_NOT_AVAILABLE,
  CLEAR_MODE_NOTE,
  DOLLAR_VIEW_NOTE,
  IMPLIED_NOTE,
  NO_STATE_NOTE,
  PROFILE_NOT_LOADED,
  PROFILE_SYNC_NOTE,
} from '@/components/profile-settings';
import { OddsFormatProvider } from '@/providers/odds-format';
import { ProfileProvider } from '@/providers/profile';
import { SettingsScreen } from '@/screens/settings';
import { errorResponse } from '@/test/api';
import { flagsAllOn } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { CLEAR_ENTITLED, CLEAR_NOT_ENTITLED, CLEAR_OPTIONS, CLEAR_PROFILE, fakeServer, NOTHING_SET } from '@/test/profile';
import { fakeSession, WithSession } from '@/test/session';

// Focus is driven by the test: each `focus()` runs the screen's focus effects again, as a tab coming back does.
const mockFocusEffects = new Set<EffectCallback>();
jest.mock('expo-router', () => {
  const router = { push: jest.fn(), navigate: jest.fn(), replace: jest.fn(), back: jest.fn(), canGoBack: jest.fn(() => true) };
  const React = jest.requireActual<typeof import('react')>('react');
  return {
    router,
    useRouter: () => router,
    useLocalSearchParams: () => ({}),
    useFocusEffect: (effect: EffectCallback) =>
      React.useEffect(() => {
        mockFocusEffects.add(effect);
        effect();
        return () => {
          mockFocusEffects.delete(effect);
        };
      }, [effect]),
    Link: ({ children }: { children: unknown }) => children,
    Stack: Object.assign(() => null, { Screen: () => null }),
  };
});
const focus = () => act(async () => mockFocusEffects.forEach((effect) => effect()));

const ON = { ...flagsAllOn, profile_settings: true };

async function renderSettings(flags: Record<string, boolean> = ON) {
  return render(
    <WithSession value={fakeSession()}>
      <WithFlags flags={flags}>
        <OddsFormatProvider>
          <ProfileProvider>
            <SettingsScreen />
          </ProfileProvider>
        </OddsFormatProvider>
      </WithFlags>
    </WithSession>,
  );
}

beforeEach(async () => {
  await AsyncStorage.clear();
  mockFocusEffects.clear();
  setAuthToken('token-a');
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('Settings with profile settings on', () => {
  it('reads the profile again each time Settings comes into focus', async () => {
    const { server, profileCalls } = fakeServer({ ...NOTHING_SET, version: 1 });
    await renderSettings();
    expect(await screen.findByText('State: Not set')).toBeOnTheScreen();
    const before = profileCalls('GET').length;

    server.doc = { ...server.doc, version: 2, state: 'NJ' };
    await focus();
    expect(profileCalls('GET')).toHaveLength(before + 1);
    expect(await screen.findByText('State: New Jersey')).toBeOnTheScreen();
  });

  it('sends only the state when a state is chosen', async () => {
    const { profileCalls } = fakeServer({ ...NOTHING_SET, version: 1, books_held: ['summit'], unit_size: 10 });
    await renderSettings();
    expect(screen.getByText(PROFILE_SYNC_NOTE)).toBeOnTheScreen();
    expect(await screen.findByText(new RegExp(`^${NO_STATE_NOTE}`))).toBeOnTheScreen();
    await fireEvent.press(await screen.findByRole('button', { name: 'Change state' }));
    await fireEvent.press(screen.getByRole('radio', { name: 'State: New Jersey' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ state: 'NJ' }]);
    expect(await screen.findByText('State: New Jersey')).toBeOnTheScreen();
  });

  it('builds the sportsbook list from the freshest document held, including a book added on another device', async () => {
    const { server, profileCalls } = fakeServer({ ...NOTHING_SET, version: 1, books_held: ['northline'] });
    await renderSettings();
    expect(await screen.findByRole('switch', { name: 'Northline' })).toBeChecked();
    // The web adds Kestrel; Settings comes back into focus and reads it.
    server.doc = { ...server.doc, version: 2, books_held: ['northline', 'kestrel'] };
    await focus();
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Kestrel' })).toBeChecked());

    await fireEvent.press(screen.getByRole('switch', { name: 'Summit' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ books_held: ['northline', 'kestrel', 'summit'] }]);
    await fireEvent.press(screen.getByRole('switch', { name: 'Northline' }));
    expect(profileCalls('PATCH').map((r) => r.body)[1]).toEqual({ books_held: ['kestrel', 'summit'] });
  });

  it('sends only the unit size, and clears it with null', async () => {
    const { profileCalls } = fakeServer({ ...NOTHING_SET, version: 1, state: 'NV' });
    await renderSettings();
    await fireEvent.changeText(await screen.findByLabelText('Unit size ($)'), '25');
    await fireEvent.press(screen.getByRole('button', { name: 'Save unit size' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ unit_size: 25 }]);
    expect(await screen.findByText('Your unit size is $25.00.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Clear the unit size' }));
    expect(profileCalls('PATCH').map((r) => r.body)[1]).toEqual({ unit_size: null });
    expect(await screen.findByText('No unit size is set.')).toBeOnTheScreen();
  });

  it('F08: offers Clear Mode when the server lists it and the plan includes it, and sends only display_mode', async () => {
    const { profileCalls } = fakeServer({ ...NOTHING_SET, version: 1 }, { options: CLEAR_OPTIONS, entitlements: CLEAR_ENTITLED });
    await renderSettings();
    const toggle = await screen.findByRole('switch', { name: 'Clear Mode' });
    expect(toggle).not.toBeChecked();
    expect(screen.getByText(CLEAR_MODE_NOTE)).toBeOnTheScreen();
    await fireEvent.press(toggle);
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ display_mode: 'clear' }]);
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Clear Mode' })).toBeChecked());
    await fireEvent.press(screen.getByRole('switch', { name: 'Clear Mode' }));
    expect(profileCalls('PATCH').map((r) => r.body)[1]).toEqual({ display_mode: 'standard' });
  });

  it('F08: does not offer Clear Mode while the server does not list it, or the plan does not include it', async () => {
    fakeServer({ ...NOTHING_SET, version: 1 }, { entitlements: CLEAR_ENTITLED });
    const view = await renderSettings();
    expect(await screen.findByText('State: Not set')).toBeOnTheScreen();
    expect(screen.queryByRole('switch', { name: 'Clear Mode' })).toBeNull();
    await view.unmount();

    fakeServer({ ...NOTHING_SET, version: 1 }, { options: CLEAR_OPTIONS, entitlements: CLEAR_NOT_ENTITLED });
    await renderSettings();
    expect(await screen.findByText('State: Not set')).toBeOnTheScreen();
    await act(async () => {});
    expect(screen.queryByRole('switch', { name: 'Clear Mode' })).toBeNull();
  });

  it('F08: a profile in Clear Mode can always leave it, even when the entitlements or the options cannot be read', async () => {
    // No entitlements document is answered: the request fails. The options still list Clear Mode.
    const first = fakeServer(CLEAR_PROFILE, { options: CLEAR_OPTIONS, entitlements: null });
    const view = await renderSettings();
    const toggle = await screen.findByRole('switch', { name: 'Clear Mode' });
    expect(toggle).toBeChecked();
    expect(screen.getByText(CLEAR_MODE_NOTE)).toBeOnTheScreen();
    await fireEvent.press(toggle);
    expect(first.profileCalls('PATCH').map((r) => r.body)).toEqual([{ display_mode: 'standard' }]);
    // Once off, turning it on again needs the entitlements: the switch goes.
    await waitFor(() => expect(screen.queryByRole('switch', { name: 'Clear Mode' })).toBeNull());
    await view.unmount();

    // Options that do not list Clear Mode (read before it went on elsewhere) do not hide the way out either.
    const second = fakeServer(CLEAR_PROFILE, { entitlements: CLEAR_NOT_ENTITLED });
    await renderSettings();
    await fireEvent.press(await screen.findByRole('switch', { name: 'Clear Mode' }));
    expect(second.profileCalls('PATCH').map((r) => r.body)).toEqual([{ display_mode: 'standard' }]);
  });

  it('F08: a refused Clear Mode says so plainly and shows the switch off again', async () => {
    const { server } = fakeServer({ ...NOTHING_SET, version: 1 }, { options: CLEAR_OPTIONS, entitlements: CLEAR_ENTITLED });
    await renderSettings();
    const toggle = await screen.findByRole('switch', { name: 'Clear Mode' });
    server.failNext = () => errorResponse(422, 'validation_error', 'Request body is invalid.');
    await fireEvent.press(toggle);
    expect(await screen.findByText(CLEAR_MODE_NOT_AVAILABLE)).toBeOnTheScreen();
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Clear Mode' })).not.toBeChecked());
  });

  it('offers implied % with its explanation and sends only the format', async () => {
    const { profileCalls } = fakeServer({ ...NOTHING_SET, version: 1 });
    await renderSettings();
    expect(await screen.findByText(new RegExp(IMPLIED_NOTE.replace(/[.%]/g, '\\$&')))).toBeOnTheScreen();
    await waitFor(() => expect(screen.getByRole('radio', { name: 'Implied %' })).toBeEnabled());
    await fireEvent.press(screen.getByRole('radio', { name: 'Implied %' }));
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ odds_format: 'implied_probability' }]);
  });

  it('does not offer the odds format while the profile could not be loaded', async () => {
    const { server, profileCalls } = fakeServer();
    server.failing = () => errorResponse(500, 'server_error', 'Something went wrong');
    await renderSettings();
    expect((await screen.findAllByText(PROFILE_NOT_LOADED)).length).toBeGreaterThan(0);
    expect(screen.getByRole('radio', { name: 'Decimal' })).toBeDisabled();
    await fireEvent.press(screen.getByRole('radio', { name: 'Decimal' }));
    expect(profileCalls('PATCH')).toHaveLength(0);
  });
});

describe('the Dollar View switch (F06)', () => {
  it('sends only {dollar_view: true}, and shows what the server stored', async () => {
    const { server, profileCalls } = fakeServer({ ...NOTHING_SET, version: 1, dollar_view: false });
    await renderSettings();
    const toggle = await screen.findByRole('switch', { name: 'Dollar View' });
    expect(toggle).not.toBeChecked();
    expect(screen.getByText(DOLLAR_VIEW_NOTE)).toBeOnTheScreen();
    await fireEvent.press(toggle);
    expect(profileCalls('PATCH').map((r) => r.body)).toEqual([{ dollar_view: true }]);
    expect(server.doc.dollar_view).toBe(true);
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Dollar View' })).toBeChecked());
    await fireEvent.press(screen.getByRole('switch', { name: 'Dollar View' }));
    expect(profileCalls('PATCH').map((r) => r.body)[1]).toEqual({ dollar_view: false });
  });

  it('is not offered while the document has no dollar_view (the flag is off)', async () => {
    const { profileCalls, sent } = fakeServer({ ...NOTHING_SET, version: 1 });
    await renderSettings();
    expect(await screen.findByText('State: Not set')).toBeOnTheScreen();
    expect(screen.queryByRole('switch', { name: 'Dollar View' })).toBeNull();
    expect(profileCalls('PATCH')).toHaveLength(0);
    // Nothing new is asked either: the one entitlements read is the account panel's (EntitlementsLine), as before F06.
    await focus();
    await waitFor(() => expect(sent().filter((r) => r.path === '/v1/me/profile/options')).not.toHaveLength(0));
    expect(sent().filter((r) => r.path === '/v1/me/entitlements')).toHaveLength(1);
  });

  it('is not offered when the server does not allow the feature', async () => {
    const { server } = fakeServer({ ...NOTHING_SET, version: 1, dollar_view: false });
    server.entitlements = { ...server.entitlements, features: { dollar_view: { enabled: false, limit: null } } } as typeof server.entitlements;
    await renderSettings();
    expect(await screen.findByText('State: Not set')).toBeOnTheScreen();
    expect(screen.queryByRole('switch', { name: 'Dollar View' })).toBeNull();
  });
});

describe('Settings with profile settings off', () => {
  it('is the screen it was: two formats, saved on this device, no profile panel and no profile call', async () => {
    const { profileCalls } = fakeServer();
    await renderSettings(flagsAllOn);
    expect(screen.getByText('American shows prices like +150 or −110. Decimal shows the same prices as 2.50 or 1.91. Your choice is saved on this device.')).toBeOnTheScreen();
    expect(screen.queryByRole('radio', { name: 'Implied %' })).toBeNull();
    expect(screen.queryByText(PROFILE_SYNC_NOTE)).toBeNull();
    await focus();
    expect(profileCalls('GET')).toHaveLength(0);
    expect(profileCalls('PATCH')).toHaveLength(0);
  });
});

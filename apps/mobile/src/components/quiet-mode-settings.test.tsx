/**
 * F11: the Quiet Mode panel in Settings and the banner's way to it. Starting a break is one press; ending one goes through
 * the confirm step, which the banner and the paused screen open but never skip. Fetch is replaced; no clock.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';

import { setAuthToken } from '@/api/client';
import type { Profile } from '@/api/types';
import { QuietBanner } from '@/components/quiet-banner';
import { QuietModeSettings } from '@/components/quiet-mode-settings';
import { HELPLINE } from '@/helpline';
import { ProfileContextForTests } from '@/providers/profile';
import { errorResponse, installFetch, jsonResponse } from '@/test/api';
import { NOTHING_SET } from '@/test/profile';
import { QUIET_OFF, QUIET_OWN, QUIET_PLAN, quietValue, WithQuiet } from '@/test/quiet';
import type { QuietValue } from '@/providers/quiet';

const SWITCH = { name: 'Quiet Mode' };

function profileWith(quiet: Profile['quiet']) {
  return { active: true, status: 'ready' as const, profile: { ...NOTHING_SET, quiet }, update: jest.fn(), reload: jest.fn(), saveError: null, dollarView: false };
}

function Panel({ value, confirmEnd = null, profileQuiet = null }: { value: QuietValue; confirmEnd?: string | null; profileQuiet?: Profile['quiet'] | null }) {
  const profile = profileQuiet ? profileWith(profileQuiet) : { active: false, status: 'off' as const, profile: null, update: jest.fn(), reload: jest.fn(), saveError: null, dollarView: false };
  return (
    <ProfileContextForTests value={profile}>
      <WithQuiet value={value}>
        <QuietModeSettings confirmEnd={confirmEnd} />
      </WithQuiet>
    </ProfileContextForTests>
  );
}

const sentBodies = (fetchMock: jest.Mock) =>
  fetchMock.mock.calls.filter(([url, init]) => String(url).endsWith('/v1/me/quiet') && init.method === 'PUT').map(([, init]) => JSON.parse(init.body));

beforeEach(() => {
  setAuthToken('token-a');
  jest.mocked(router.push).mockReset();
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('QuietModeSettings', () => {
  it('is a switch with a label and a status; turning it on sends exactly {on: true}', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    const value = quietValue(QUIET_OFF);
    await render(<Panel value={value} />);
    const toggle = screen.getByRole('switch', SWITCH);
    expect(toggle.props.accessibilityState).toMatchObject({ checked: false, disabled: false });
    expect(screen.getAllByText('Off')).toHaveLength(2); // the switch's own label and the status line
    expect(screen.getByText(/Take a break from betting markets\./)).toBeOnTheScreen();
    await act(async () => fireEvent.press(toggle));
    await waitFor(() => expect(value.apply).toHaveBeenCalledWith(QUIET_OWN));
    expect(sentBodies(fetchMock)).toEqual([{ on: true }]);
  });

  it('ends a break only through the confirm step, and "Keep it on" leaves it running', async () => {
    const { fetchMock } = installFetch();
    const value = quietValue(QUIET_OWN);
    await render(<Panel value={value} />);
    const toggle = screen.getByRole('switch', SWITCH);
    expect(toggle.props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByText(/^On since /)).toBeOnTheScreen();

    await act(async () => fireEvent.press(toggle));
    expect(screen.getByTestId('quiet-confirm')).toBeOnTheScreen();
    expect(screen.getByText('End Quiet Mode now? Current prices, lines and alerts come back.')).toBeOnTheScreen();
    expect(fetchMock).not.toHaveBeenCalled();
    // "Keep it on" is the first action of the step.
    const buttons = screen.getAllByRole('button').map((b) => b.props.accessibilityLabel);
    expect(buttons.indexOf('Keep it on')).toBeLessThan(buttons.indexOf('End Quiet Mode'));

    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'Keep it on' })));
    expect(screen.queryByTestId('quiet-confirm')).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();

    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OFF));
    await act(async () => fireEvent.press(toggle));
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    await waitFor(() => expect(value.apply).toHaveBeenCalledWith(QUIET_OFF));
    expect(sentBodies(fetchMock)).toEqual([{ on: false }]);
  });

  it('keeps the switch where it was and says so when a change is refused', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(errorResponse(500, 'server_error', 'Something went wrong'));
    const value = quietValue(QUIET_OFF);
    await render(<Panel value={value} />);
    await act(async () => fireEvent.press(screen.getByRole('switch', SWITCH)));
    expect(await screen.findByText('Quiet Mode was not changed. Try again.')).toBeOnTheScreen();
    expect(value.apply).not.toHaveBeenCalled();
    expect(screen.getByRole('switch', SWITCH).props.accessibilityState).toMatchObject({ checked: false });
  });

  it('opens straight on the confirm step from End Quiet Mode, once the break is known', async () => {
    installFetch();
    const { rerender } = await render(<Panel value={quietValue(null, { status: 'loading' })} confirmEnd="1" />);
    expect(screen.queryByTestId('quiet-confirm')).toBeNull();
    expect(screen.getByRole('switch', SWITCH).props.accessibilityState).toMatchObject({ disabled: true });
    await rerender(<Panel value={quietValue(QUIET_OWN)} confirmEnd="1" />);
    expect(screen.getByTestId('quiet-confirm')).toBeOnTheScreen();
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'Keep it on' })));
    // A second press of End Quiet Mode (a new request) opens it again.
    await rerender(<Panel value={quietValue(QUIET_OWN)} confirmEnd="2" />);
    expect(screen.getByTestId('quiet-confirm')).toBeOnTheScreen();
  });

  it("shows a plan's break with its end and no way to end it here", async () => {
    installFetch();
    await render(<Panel value={quietValue(QUIET_PLAN)} confirmEnd="1" />);
    expect(screen.getByRole('switch', SWITCH).props.accessibilityState).toMatchObject({ checked: false });
    expect(screen.getByText(/^Quiet Mode is on\. Plan Mode started this break\. It ends /)).toBeOnTheScreen();
    expect(screen.queryByTestId('quiet-confirm')).toBeNull();
  });

  it('disables the switch and says so when Quiet Mode could not be loaded', async () => {
    installFetch();
    await render(<Panel value={quietValue(null, { status: 'error' })} />);
    expect(screen.getByRole('switch', SWITCH).props.accessibilityState).toMatchObject({ disabled: true });
    expect(screen.getByText('Quiet Mode could not be loaded. Try again.')).toBeOnTheScreen();
  });

  it("offers End Quiet Mode when the read failed but the profile says the user's own break runs, and reads again after", async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OFF));
    const failed = quietValue(null, { status: 'error' });
    await render(<Panel value={failed} profileQuiet={{ on: true, source: 'user', since: QUIET_OWN.since, until: null }} />);
    expect(screen.getByTestId('quiet-end-only')).toBeOnTheScreen();
    expect(screen.queryByText('Quiet Mode could not be loaded. Try again.')).toBeNull();
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    expect(await screen.findByText('Quiet Mode is off.')).toBeOnTheScreen();
    expect(sentBodies(fetchMock)).toEqual([{ on: false }]);
    expect(failed.reload).toHaveBeenCalledTimes(1);

    // A plan's break cannot be ended here, so a failed read still shows the disabled switch.
    await render(<Panel value={quietValue(null, { status: 'error' })} profileQuiet={{ on: true, source: 'plan', since: QUIET_PLAN.since, until: QUIET_PLAN.until }} />);
    expect(screen.getByText('Quiet Mode could not be loaded. Try again.')).toBeOnTheScreen();
  });

  it("with the flag off, offers only End Quiet Mode for the user's own stored break, and nothing otherwise", async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OFF));
    const off = quietValue(null);
    await render(<Panel value={off} profileQuiet={{ on: true, source: 'user', since: QUIET_OWN.since, until: null }} />);
    expect(screen.getByTestId('quiet-end-only')).toBeOnTheScreen();
    expect(screen.getByText('Quiet Mode is on.')).toBeOnTheScreen();
    expect(screen.queryByRole('switch')).toBeNull();
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    expect(await screen.findByText('Quiet Mode is off.')).toBeOnTheScreen();
    expect(sentBodies(fetchMock)).toEqual([{ on: false }]);

    await render(<Panel value={off} profileQuiet={{ on: true, source: 'plan', since: QUIET_PLAN.since, until: QUIET_PLAN.until }} />);
    expect(screen.toJSON()).toBeNull();
    await render(<Panel value={off} />);
    expect(screen.toJSON()).toBeNull();
  });
});

describe('QuietBanner', () => {
  it("leads End Quiet Mode to the Settings confirm step, and offers the user's bets and the helpline", async () => {
    await render(
      <WithQuiet value={quietValue(QUIET_OWN)}>
        <QuietBanner />
      </WithQuiet>,
    );
    expect(screen.getByText('Quiet Mode is on. Current prices, lines and alerts are paused until you end it.')).toBeOnTheScreen();
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'End Quiet Mode' })));
    expect(router.push).toHaveBeenCalledWith({ pathname: '/settings', params: expect.objectContaining({ quiet: 'end' }) });
    await act(async () => fireEvent.press(screen.getByRole('button', { name: 'Your bets' })));
    expect(router.push).toHaveBeenLastCalledWith('/tracker');
    expect(screen.getByRole('link', { name: `Call the ${HELPLINE.name}, ${HELPLINE.digits}` })).toBeOnTheScreen();
  });

  it("says Plan Mode started a plan's break and offers no end", async () => {
    await render(
      <WithQuiet value={quietValue(QUIET_PLAN)}>
        <QuietBanner />
      </WithQuiet>,
    );
    expect(screen.getByText(/^Quiet Mode is on\. Plan Mode started this break\. It ends /)).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'End Quiet Mode' })).toBeNull();
  });

  it('renders nothing while off, loading or on an error', async () => {
    for (const value of [quietValue(null), quietValue(QUIET_OFF), quietValue(null, { status: 'loading' }), quietValue(null, { status: 'error' })]) {
      await render(
        <WithQuiet value={value}>
          <QuietBanner />
        </WithQuiet>,
      );
      expect(screen.toJSON()).toBeNull();
    }
  });
});

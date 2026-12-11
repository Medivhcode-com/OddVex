/**
 * F11: the Quiet Mode provider. It reads the user's break at sign-in, on each return to the foreground and when Settings
 * asks; it makes no call while the `quiet_mode` flag is off or nobody is signed in. Fetch is replaced; nothing waits on a
 * clock.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { AppState, Pressable, Text, View } from 'react-native';

import { setAuthToken } from '@/api/client';
import { QuietProvider, useQuiet } from '@/providers/quiet';
import { errorResponse, installFetch, jsonResponse } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { QUIET_OFF, QUIET_OWN } from '@/test/quiet';
import { fakeSession, WithSession } from '@/test/session';

function Probe() {
  const { active, status, quiet, reload, apply } = useQuiet();
  return (
    <View>
      <Text testID="quiet">{[String(active), status, quiet ? String(quiet.on) : '-'].join('|')}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel="reload" onPress={reload} />
      <Pressable accessibilityRole="button" accessibilityLabel="apply" onPress={() => apply(QUIET_OFF)} />
    </View>
  );
}

function App({ flag = true, signedIn = true }: { flag?: boolean; signedIn?: boolean }) {
  return (
    <WithSession value={fakeSession(signedIn ? {} : { user: null })}>
      <WithFlags flags={{ quiet_mode: flag }}>
        <QuietProvider>
          <Probe />
        </QuietProvider>
      </WithFlags>
    </WithSession>
  );
}

const shown = () => screen.getByTestId('quiet').props.children as string;
const quietCalls = (fetchMock: jest.Mock) => fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/v1/me/quiet'));

function foreground() {
  for (const [, listener] of jest.mocked(AppState.addEventListener).mock.calls) listener('active');
}

beforeEach(() => {
  setAuthToken('token-a');
  jest.spyOn(AppState, 'addEventListener');
});
afterEach(() => {
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('QuietProvider', () => {
  it('makes no call while the flag is off or nobody is signed in', async () => {
    const { fetchMock } = installFetch();
    await render(<App flag={false} />);
    expect(shown()).toBe('false|off|-');
    await act(async () => foreground());
    await render(<App signedIn={false} />);
    expect(shown()).toBe('false|off|-');
    await act(async () => foreground());
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('is loading until the first answer, then holds it', async () => {
    const { fetchMock } = installFetch();
    let answer: (response: unknown) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    await render(<App />);
    expect(shown()).toBe('true|loading|-');
    await act(async () => answer(jsonResponse(QUIET_OWN)));
    await waitFor(() => expect(shown()).toBe('true|ready|true'));
    expect(quietCalls(fetchMock)).toHaveLength(1);
    expect(fetchMock.mock.calls[0][1].headers.authorization).toBe('Bearer token-a');
  });

  it('reads again on each return to the foreground and when asked, and takes a change answer', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OFF));
    await render(<App />);
    await waitFor(() => expect(shown()).toBe('true|ready|false'));

    // A break started on another device shows at the next foreground.
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    await act(async () => foreground());
    await waitFor(() => expect(shown()).toBe('true|ready|true'));

    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OFF));
    await act(async () => fireEvent.press(screen.getByLabelText('reload')));
    await waitFor(() => expect(shown()).toBe('true|ready|false'));
    expect(quietCalls(fetchMock)).toHaveLength(3);

    // The answer of a PUT replaces the state without another read.
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    await act(async () => foreground());
    await waitFor(() => expect(shown()).toBe('true|ready|true'));
    await act(async () => fireEvent.press(screen.getByLabelText('apply')));
    expect(shown()).toBe('true|ready|false');
    expect(quietCalls(fetchMock)).toHaveLength(4);
  });

  it('reads a 404 as off, and a failed first read as an error that keeps no answer', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(errorResponse(404, 'feature_disabled', 'This feature is not available', { flag: 'quiet_mode' }));
    await render(<App />);
    await waitFor(() => expect(shown()).toBe('false|off|-'));

    fetchMock.mockResolvedValueOnce(errorResponse(500, 'server_error', 'Something went wrong'));
    await render(<App key="again" />);
    await waitFor(() => expect(shown()).toBe('true|error|-'));
  });

  it('drops the answer of a read that started before a change made here', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    await render(<App />);
    await waitFor(() => expect(shown()).toBe('true|ready|true'));

    // A foreground read goes out while the break is on, and is slow.
    let answer: (response: unknown) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    await act(async () => foreground());
    await waitFor(() => expect(quietCalls(fetchMock)).toHaveLength(2));
    // Meanwhile the user ends the break here; the PUT's answer is taken.
    await act(async () => fireEvent.press(screen.getByLabelText('apply')));
    expect(shown()).toBe('true|ready|false');
    // The slow read answers with the state before the change: it must not bring the break back on screen.
    await act(async () => answer(jsonResponse(QUIET_OWN)));
    await act(async () => {
      await Promise.resolve();
    });
    expect(shown()).toBe('true|ready|false');

    // A read that starts after the change is taken as usual.
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    await act(async () => foreground());
    await waitFor(() => expect(shown()).toBe('true|ready|true'));
  });

  it('keeps the last answer when a later read fails', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(QUIET_OWN));
    await render(<App />);
    await waitFor(() => expect(shown()).toBe('true|ready|true'));
    fetchMock.mockResolvedValueOnce(errorResponse(500, 'server_error', 'Something went wrong'));
    await act(async () => foreground());
    await waitFor(() => expect(quietCalls(fetchMock)).toHaveLength(2));
    expect(shown()).toBe('true|ready|true');
  });
});

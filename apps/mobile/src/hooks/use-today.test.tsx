import { act, renderHook } from '@testing-library/react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { AppState, type AppStateStatus } from 'react-native';
import type { ReactNode } from 'react';

import { setAuthToken } from '@/api/client';
import type { Today } from '@/api/types';
import { useRememberResearch, useToday } from '@/hooks/use-today';
import { researchKey } from '@/session/research';
import { installFetch, jsonResponse } from '@/test/api';
import { user } from '@/test/fixtures';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';

const base: Today = {
  as_of: '2026-11-15T20:00:00Z',
  rules: 'today@1',
  needs_attention: false,
  message: 'Nothing needs your attention right now.',
  cards: [],
  more: { settlements: 0, watchlist: 0, alerts: 0 },
  refresh: { live: false, interval_seconds: null },
};

function serveToday(refresh: Today['refresh']) {
  const { fetchMock, sent } = installFetch();
  fetchMock.mockImplementation(async () => jsonResponse({ ...base, refresh }));
  return { fetchMock, sent, todayCalls: () => sent().filter((r) => r.path.startsWith('/v1/me/today')).length };
}

function wrapper(session = fakeSession(), flags: Record<string, boolean> = { today: true }) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <WithFlags flags={flags}>
        <WithSession value={session}>{children}</WithSession>
      </WithFlags>
    );
  };
}

beforeEach(async () => {
  setAuthToken('token-1');
  await AsyncStorage.clear();
});
afterEach(() => {
  setAuthToken(null);
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe('useToday: live refresh is the paid part', () => {
  it('schedules no refresh when the plan does not include it', async () => {
    jest.useFakeTimers();
    const { todayCalls } = serveToday({ live: false, interval_seconds: null });
    await renderHook(() => useToday(user.id), { wrapper: wrapper() });
    await act(async () => jest.advanceTimersByTimeAsync(0));
    expect(todayCalls()).toBe(1);
    await act(async () => jest.advanceTimersByTimeAsync(10 * 60_000));
    expect(todayCalls()).toBe(1);
  });

  it('fetches once per interval while focused and in the foreground, and stops in the background', async () => {
    jest.useFakeTimers();
    let emit: (state: AppStateStatus) => void = () => {};
    jest.spyOn(AppState, 'addEventListener').mockImplementation((_type, listener) => {
      const previous = emit;
      emit = (state) => {
        previous(state);
        (listener as (state: AppStateStatus) => void)(state);
      };
      return { remove: jest.fn() } as never;
    });
    const { todayCalls } = serveToday({ live: true, interval_seconds: 60 });
    await renderHook(() => useToday(user.id), { wrapper: wrapper() });
    await act(async () => jest.advanceTimersByTimeAsync(0));
    expect(todayCalls()).toBe(1);
    await act(async () => jest.advanceTimersByTimeAsync(59_999));
    expect(todayCalls()).toBe(1);
    await act(async () => jest.advanceTimersByTimeAsync(1));
    expect(todayCalls()).toBe(2);
    for (const expected of [3, 4]) {
      await act(async () => jest.advanceTimersByTimeAsync(60_000));
      expect(todayCalls()).toBe(expected);
    }
    await act(async () => emit('background'));
    for (let minute = 0; minute < 5; minute += 1) await act(async () => jest.advanceTimersByTimeAsync(60_000));
    expect(todayCalls()).toBe(4);
  });

  it('fetches again when a bet changes in the app', async () => {
    const { todayCalls } = serveToday({ live: false, interval_seconds: null });
    let session = fakeSession();
    function Changing({ children }: { children: ReactNode }) {
      return (
        <WithFlags flags={{ today: true }}>
          <WithSession value={session}>{children}</WithSession>
        </WithFlags>
      );
    }
    const { rerender } = await renderHook(() => useToday(user.id), { wrapper: Changing });
    await act(async () => {});
    expect(todayCalls()).toBe(1);
    session = fakeSession({ revision: { ...session.revision, bets: 1 } });
    await rerender({});
    await act(async () => {});
    expect(todayCalls()).toBe(2);
  });
});

describe('the research reference', () => {
  it('is sent for the account that opened it, and kept per account', async () => {
    await AsyncStorage.setItem(researchKey(user.id), 'player:plr_nba_psl_1');
    await AsyncStorage.setItem(researchKey('usr_other'), 'event:evt_other');
    const { sent } = serveToday({ live: false, interval_seconds: null });
    await renderHook(() => useToday(user.id), { wrapper: wrapper() });
    await act(async () => {});
    expect(sent()[0].path).toBe('/v1/me/today?research=player%3Aplr_nba_psl_1');
  });

  it('is written only while the flag is on', async () => {
    await renderHook(() => useRememberResearch('event:evt_1'), { wrapper: wrapper(fakeSession(), {}) });
    await act(async () => {});
    expect(await AsyncStorage.getItem(researchKey(user.id))).toBeNull();
    await renderHook(() => useRememberResearch('event:evt_1'), { wrapper: wrapper() });
    await act(async () => {});
    expect(await AsyncStorage.getItem(researchKey(user.id))).toBe('event:evt_1');
  });
});

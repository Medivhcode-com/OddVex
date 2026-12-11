import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { getToday } from '@/api/client';
import type { Today } from '@/api/types';
import { useReloadOnReturn } from '@/hooks/use-notifications';
import { useResource, type Resource } from '@/hooks/use-resource';
import { useFlag } from '@/providers/flags';
import { useSession } from '@/providers/session';
import { readResearch, rememberResearch } from '@/session/research';

/**
 * Today for the signed-in user (F04). Fetched when the screen opens, when it comes back into focus, when the app
 * returns to the foreground and after the user's bets, watchlist, alerts or staking reminder change in the app.
 * When the account's plan includes live refresh (`refresh.live`, decided by the API), it is also fetched every
 * `interval_seconds` while the screen is focused and the app is in the foreground. Nothing else is decided here.
 */
export function useToday(userId: string): Resource<Today> {
  const { revision } = useSession();
  const changes = revision.bets * 1_000_000 + revision.watchlist * 10_000 + revision.alerts * 100 + revision.reminder;
  const today = useResource(
    `today:${userId}`,
    async (signal) => getToday(await readResearch(userId), signal),
    changes,
  );
  useReloadOnReturn(today.reload);
  useLiveRefresh(today.data?.refresh, today.reload);
  return today;
}

/** One reload every `interval_seconds` while focused and in the foreground, only when `refresh.live`. */
export function useLiveRefresh(refresh: Today['refresh'] | undefined, reload: () => void): void {
  const [focused, setFocused] = useState(false);
  const [active, setActive] = useState(AppState.currentState !== 'background');
  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      return () => setFocused(false);
    }, []),
  );
  useEffect(() => {
    const subscription = AppState.addEventListener('change', (state) => setActive(state === 'active'));
    return () => subscription.remove();
  }, []);
  const live = refresh?.live === true;
  const seconds = refresh?.interval_seconds ?? null;
  useEffect(() => {
    if (!live || !seconds || seconds <= 0 || !focused || !active) return;
    const id = setInterval(reload, seconds * 1000);
    return () => clearInterval(id);
  }, [live, seconds, focused, active, reload]);
}

/** Remembers the game or player on screen for Today's research card, only while the flag is on and signed in. */
export function useRememberResearch(research: string | null): void {
  const { user } = useSession();
  const on = useFlag('today');
  const userId = user?.id ?? null;
  useFocusEffect(
    useCallback(() => {
      if (on && userId && research) void rememberResearch(userId, research);
    }, [on, userId, research]),
  );
}

import { router } from 'expo-router';
import { createContext, use, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import * as api from '@/api/client';
import type { AuthResponse, User } from '@/api/types';
import { dropDrafts, holdDrafts, releaseDrafts } from '@/session/drafts';
import { clearSession, loadSession, saveSession } from '@/session/store';

type Topic = 'bets' | 'watchlist' | 'alerts' | 'notifications' | 'reminder' | 'community';

export type SessionValue = {
  /** `loading` only while the saved session is being read at launch. */
  status: 'loading' | 'signedOut' | 'signedIn';
  user: User | null;
  logIn: (email: string, password: string) => Promise<void>;
  createAccount: (input: { email: string; password: string; display_name: string }) => Promise<void>;
  /**
   * Asks the API to end every session of the account (`POST /v1/auth/logout`), then clears the token from
   * memory and SecureStore. The local clear happens whatever the API answers, including no answer at all.
   * `local: true` skips the API call: used after a password reset, which has already ended every session of
   * the account the link was for.
   */
  logOut: (options?: { local?: boolean }) => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  deleteAccount: () => Promise<void>;
  /** Reads `GET /v1/me` again, after something outside this provider changed the user (a confirmed email). */
  refreshUser: () => Promise<void>;
  /**
   * True after the API said the account is suspended (401 on a call, or 403 on log in). The session on this
   * device has been cleared; the log in screen explains. Cleared by the next successful log in.
   */
  suspended: boolean;
  /**
   * Counters that go up when the user's bets, watchlist, alert rules, notifications, staking reminder or
   * community profile, follows and blocks change, so every screen showing them reloads.
   */
  revision: Record<Topic, number>;
  changed: (topic: Topic) => void;
};

export const NO_CHANGES: Record<Topic, number> = { bets: 0, watchlist: 0, alerts: 0, notifications: 0, reminder: 0, community: 0 };

const signedOut: SessionValue = {
  status: 'signedOut',
  user: null,
  logIn: async () => {},
  createAccount: async () => {},
  logOut: async () => {},
  changePassword: async () => {},
  deleteAccount: async () => {},
  refreshUser: async () => {},
  suspended: false,
  revision: NO_CHANGES,
  changed: () => {},
};

export const SessionContext = createContext<SessionValue>(signedOut);

/**
 * Holds who is logged in. The token is in memory (handed to the API client) and in SecureStore so it survives
 * a restart. When the API rejects the token, the session is cleared and the log in screen opens.
 *
 * It also decides what happens to unsaved form input (`src/session/drafts.ts`). A session the API ended
 * (an expired or replaced token) keeps it, so the same person finds the form as they left it after logging in
 * again. Logging out, deleting the account, a suspension and a log in by a different account discard it.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<{ status: SessionValue['status']; user: User | null }>({ status: 'loading', user: null });
  const [suspended, setSuspended] = useState(false);
  const [revision, setRevision] = useState<Record<Topic, number>>(NO_CHANGES);
  // Bumped whenever the session changes, so a slow launch-time check cannot overwrite a newer log in or log out.
  const epoch = useRef(0);
  // Whose unsaved form input may be held. Not cleared when the API ends the session, so the next log in can be compared with it.
  const lastUserId = useRef<string | null>(null);
  // Quiet Mode (F11): requests that send the token when there is one wait until the saved session is read, so the first
  // screen's market request at launch carries the token and the API's suppression hook (P0.6) knows who is asking.
  // Taken while rendering (once, as the initial state), because the first screen's effects run before this provider's
  // own effects. The launch effect below takes the same hold and releases it.
  useState(() => api.holdUntilSessionKnown());

  const end = useCallback(async (reason?: 'suspended' | 'expired') => {
    epoch.current += 1;
    // Before the state change below takes the forms off the screen.
    if (reason === 'expired') holdDrafts();
    else dropDrafts();
    api.setAuthToken(null);
    setState({ status: 'signedOut', user: null });
    setSuspended(reason === 'suspended');
    await clearSession();
  }, []);

  const begin = useCallback(async (auth: AuthResponse) => {
    epoch.current += 1;
    if (lastUserId.current === auth.user.id) releaseDrafts();
    else dropDrafts();
    lastUserId.current = auth.user.id;
    api.setAuthToken(auth.access_token);
    setState({ status: 'signedIn', user: auth.user });
    setSuspended(false);
    try {
      await saveSession(auth);
    } catch {
      // The keystore refused the write. The session still works until the app closes.
    }
  }, []);

  useEffect(() => {
    api.setUnauthorizedHandler((error) => {
      void end(api.isAccountSuspended(error) ? 'suspended' : 'expired');
      router.push('/login');
    });
    return () => api.setUnauthorizedHandler(null);
  }, [end]);

  useEffect(() => {
    const started = epoch.current;
    // The same hold as the one taken while rendering (or a new one if an earlier run of this effect released it).
    const release = api.holdUntilSessionKnown();
    loadSession().then((saved) => {
      if (epoch.current !== started) {
        // A log in or log out came first and has already set the token.
        release();
        return;
      }
      if (!saved) {
        setState({ status: 'signedOut', user: null });
        release();
        return;
      }
      api.setAuthToken(saved.token);
      release();
      lastUserId.current = saved.user.id;
      setState({ status: 'signedIn', user: saved.user });
      // Confirm the token still works and pick up profile changes. A 401 here ends the session through the
      // handler above; any other failure (offline) leaves the saved session in place.
      api.getMe().then(
        (user) => {
          if (epoch.current === started) setState({ status: 'signedIn', user });
        },
        () => {},
      );
    });
    // Unmounted before the read finished: nothing waits for it any more.
    return release;
  }, []);

  const value = useMemo<SessionValue>(
    () => ({
      ...state,
      revision,
      changed: (topic) => setRevision((current) => ({ ...current, [topic]: current[topic] + 1 })),
      suspended,
      logIn: async (email, password) => {
        try {
          await begin(await api.login(email, password));
        } catch (error) {
          // 403 `account_suspended`: nothing of this account stays on the device.
          if (api.isAccountSuspended(error)) await end('suspended');
          throw error;
        }
      },
      createAccount: async (input) => begin(await api.register(input)),
      logOut: async (options) => {
        if (!options?.local) {
          try {
            await api.logout();
          } catch {
            // Offline, timed out or already rejected. The device is signed out either way.
          }
        }
        await end();
      },
      refreshUser: async () => {
        const started = epoch.current;
        const user = await api.getMe();
        if (epoch.current === started) setState({ status: 'signedIn', user });
      },
      changePassword: async (currentPassword, newPassword) => begin(await api.changePassword(currentPassword, newPassword)),
      deleteAccount: async () => {
        await api.deleteAccount();
        await end();
      },
    }),
    [state, suspended, revision, begin, end],
  );

  return <SessionContext value={value}>{children}</SessionContext>;
}

export function useSession(): SessionValue {
  return use(SessionContext);
}

/** Opens the log in screen. Used wherever a signed-out person taps something that needs an account. */
export function openLogin(): void {
  router.push('/login');
}

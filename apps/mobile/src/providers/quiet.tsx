import { createContext, use, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { getQuietMode, isFeatureDisabled } from '@/api/client';
import type { QuietMode } from '@/api/types';
import { useFlag } from '@/providers/flags';
import { useSession } from '@/providers/session';
import type { QuietStatus } from '@/utils/quiet';

export type QuietValue = {
  /** The `quiet_mode` flag reads as on and someone is signed in. Otherwise nothing is read. */
  active: boolean;
  /** `loading` until the first answer; `error` when the first read failed. A later failed read keeps the last answer. */
  status: QuietStatus;
  quiet: QuietMode | null;
  /** Reads Quiet Mode again (Settings calls it each time it comes into focus). */
  reload: () => void;
  /** Takes the answer of a change made here. */
  apply: (quiet: QuietMode) => void;
};

const OFF: QuietValue = {
  active: false,
  status: 'off',
  quiet: null,
  reload: () => {},
  apply: () => {},
};

const QuietContext = createContext<QuietValue>(OFF);

type Held = {
  scope: string | null;
  quiet: QuietMode | null;
  failed: boolean;
  disabled: boolean;
};

/**
 * Quiet Mode for the app (F11). The server holds the user's break; this holds its last answer. It reads it when it becomes
 * active (the `quiet_mode` flag on and someone signed in), each time the app returns to the foreground, when Settings
 * comes into focus, and takes each change's answer. While the flag is off, or nobody is signed in, it reads nothing and
 * every screen renders as before F11. A 404 (the flag was switched off between two reads) reads as off.
 */
export function QuietProvider({ children }: { children: ReactNode }) {
  const { user } = useSession();
  const flagOn = useFlag('quiet_mode');
  const userId = user?.id ?? null;
  const scope = flagOn && userId ? userId : null;

  const [held, setHeld] = useState<Held>({
    scope: null,
    quiet: null,
    failed: false,
    disabled: false,
  });
  const [attempt, setAttempt] = useState(0);
  const current = useRef(scope);
  useEffect(() => {
    current.current = scope;
  }, [scope]);
  // Counts the changes made here. A read that started before the latest change answers with the state before it, so its
  // answer is dropped: otherwise a slow read (foreground, Settings focus) could undo the switch the user just moved.
  const changes = useRef(0);

  useEffect(() => {
    if (!scope) return;
    const controller = new AbortController();
    const startedAt = changes.current;
    const stale = () => controller.signal.aborted || changes.current !== startedAt;
    getQuietMode(controller.signal).then(
      (quiet) => {
        if (!stale()) setHeld({ scope, quiet, failed: false, disabled: false });
      },
      (error: unknown) => {
        if (stale()) return;
        if (isFeatureDisabled(error)) setHeld({ scope, quiet: null, failed: false, disabled: true });
        else setHeld((prev) => (prev.scope === scope ? { ...prev, failed: true } : { scope, quiet: null, failed: true, disabled: false }));
      },
    );
    return () => controller.abort();
  }, [scope, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active' && current.current) reload();
    });
    return () => subscription.remove();
  }, [reload]);

  const apply = useCallback((quiet: QuietMode) => {
    changes.current += 1;
    const forScope = current.current;
    if (forScope) setHeld({ scope: forScope, quiet, failed: false, disabled: false });
  }, []);

  const mine = held.scope === scope ? held : null;
  const value = useMemo<QuietValue>(() => {
    if (!scope || mine?.disabled) return OFF;
    const status: QuietStatus = mine?.quiet ? 'ready' : mine?.failed ? 'error' : 'loading';
    return { active: true, status, quiet: mine?.quiet ?? null, reload, apply };
  }, [scope, mine, reload, apply]);

  return <QuietContext value={value}>{children}</QuietContext>;
}

export function useQuiet(): QuietValue {
  return use(QuietContext);
}

/** For component tests: provides a fixed Quiet Mode value. */
export const QuietContextForTests = QuietContext;

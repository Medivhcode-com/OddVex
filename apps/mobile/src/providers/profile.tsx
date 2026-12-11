import { createContext, use, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { ApiError, describeError, getProfile, setDollarView, updateProfile } from '@/api/client';
import type { Profile, ProfileUpdate } from '@/api/types';
import { DollarViewContext } from '@/providers/dollar-view';
import { useFlag } from '@/providers/flags';
import { OddsFormatContext, useOddsFormat, type OddsFormatValue } from '@/providers/odds-format';
import { useSession } from '@/providers/session';
import type { OddsFormat } from '@/utils/format';
import { accountOddsFormat, narrowFormat, newerProfile, normaliseProfile, withPending } from '@/utils/profile';

export const PROFILE_NOT_SAVED = 'That setting was not saved. Try again.';

export type ProfileValue = {
  /** The `profile_settings` flag is on and someone is signed in. Otherwise nothing is read or sent. */
  active: boolean;
  /** `error`: the first read failed and there is no document to show. A later failed read keeps the last one. */
  status: 'off' | 'loading' | 'ready' | 'error';
  /** What the screen shows: the server's document with the changes still on their way laid over it. */
  profile: Profile | null;
  /**
   * Sends only the fields given; shows them at once and puts the server value back if the change is refused.
   * `refused` replaces the server's message when it refuses the change (422 or 403), for a control whose refusal has
   * a plain meaning (F08's Clear Mode switch).
   */
  update: (change: ProfileUpdate, refused?: string) => void;
  /** Reads the document again (Settings calls it each time it comes into focus). */
  reload: () => void;
  saveError: string | null;
  /**
   * Dollar View (F06): the server's document holds `dollar_view: true`. Requests of the 18 Dollar View operations then
   * carry the parameter, and `useResource` reloads every screen's data when this changes.
   */
  dollarView: boolean;
};

const OFF: ProfileValue = { active: false, status: 'off', profile: null, update: () => {}, reload: () => {}, saveError: null, dollarView: false };

/** Exported for component tests (`src/test/profile.ts`), as `SessionContext` is. */
export const ProfileContext = createContext<ProfileValue>(OFF);

type Loaded = { scope: string | null; held: Profile | null; failed: boolean };
type Pending = { scope: string | null; fields: Partial<Record<keyof ProfileUpdate, { value: unknown; token: number }>> };

/**
 * The account's profile settings (P0.4). The server is the source of truth: this holds the last document it answered
 * and never edits it locally. It reads the document when it becomes active (flag on and signed in), each time the app
 * returns to the foreground, when Settings comes into focus, and takes every write's answer. Of two documents it keeps
 * the arriving one unless its version is lower (`newerProfile`). So a change made on another device shows here on the
 * next of those reads; there is no push.
 *
 * It also provides the odds format to everything below it: the device's value while the flag is off (narrowed to
 * American and Decimal) or nobody is signed in; the account's value once the account holds one; the device's value
 * while the account holds no choice (`accountOddsFormat` null, whatever the version), so switching the flag on, saving
 * another setting, or a quiet written on the server does not overwrite a device choice. While the profile is loading
 * or could not be loaded, the choice is shown from the device and is not offered.
 */
export function ProfileProvider({ children }: { children: ReactNode }) {
  const { user } = useSession();
  const flagOn = useFlag('profile_settings');
  const device = useOddsFormat();
  const userId = user?.id ?? null;
  const scope = flagOn && userId ? userId : null;

  const [loaded, setLoaded] = useState<Loaded>({ scope: null, held: null, failed: false });
  const [pending, setPending] = useState<Pending>({ scope: null, fields: {} });
  const [saveError, setSaveError] = useState<{ scope: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const current = useRef(scope);
  const seq = useRef(0);
  useEffect(() => {
    current.current = scope;
  }, [scope]);

  const adopt = useCallback((forScope: string, doc: Profile) => {
    const incoming = normaliseProfile(doc);
    setLoaded((prev) => ({ scope: forScope, held: prev.scope === forScope ? newerProfile(prev.held, incoming) : incoming, failed: false }));
  }, []);

  useEffect(() => {
    if (!scope) return;
    const controller = new AbortController();
    getProfile(controller.signal).then(
      (doc) => {
        if (!controller.signal.aborted) adopt(scope, doc);
      },
      () => {
        if (!controller.signal.aborted) setLoaded((prev) => (prev.scope === scope ? { ...prev, failed: true } : { scope, held: null, failed: true }));
      },
    );
    return () => controller.abort();
  }, [scope, attempt, adopt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active' && current.current) reload();
    });
    return () => subscription.remove();
  }, [reload]);

  const update = useCallback(
    (change: ProfileUpdate, refused?: string) => {
      const forScope = current.current;
      if (!forScope) return;
      const token = ++seq.current;
      const keys = Object.keys(change) as (keyof ProfileUpdate)[];
      setSaveError(null);
      setPending((prev) => {
        const fields = prev.scope === forScope ? { ...prev.fields } : {};
        for (const key of keys) fields[key] = { value: change[key], token };
        return { scope: forScope, fields };
      });
      // Drops this change's overrides, unless a later change of the same field has replaced them.
      const settle = () =>
        setPending((prev) => {
          if (prev.scope !== forScope) return prev;
          const fields = { ...prev.fields };
          for (const key of keys) if (fields[key]?.token === token) delete fields[key];
          return { scope: forScope, fields };
        });
      updateProfile(change).then(
        (doc) => {
          if (current.current === forScope) adopt(forScope, doc);
          settle();
        },
        (error: unknown) => {
          settle();
          if (current.current !== forScope) return;
          const plain = refused !== undefined && error instanceof ApiError && (error.status === 422 || error.status === 403);
          setSaveError({ scope: forScope, message: plain ? refused : describeError(error, PROFILE_NOT_SAVED) });
        },
      );
    },
    [adopt],
  );

  const held = loaded.scope === scope ? loaded.held : null;
  const failed = loaded.scope === scope && loaded.failed;
  // Dollar View follows the document the server answered (never a change still on its way). Set while rendering, so
  // the screens' effects that run after this render already send it.
  const dollarView = held?.dollar_view === true;
  setDollarView(Boolean(scope) && dollarView);
  const overrides = useMemo(() => {
    const out: ProfileUpdate = {};
    if (pending.scope === scope) for (const [key, entry] of Object.entries(pending.fields)) (out as Record<string, unknown>)[key] = entry?.value;
    return out;
  }, [pending, scope]);
  const shown = useMemo(() => (held ? withPending(held, overrides) : null), [held, overrides]);

  // Once the account holds a choice, the device store follows it, so the app opens on it next time. A row created by
  // another setting holds no format and leaves the device store alone.
  const { format: deviceFormat, setFormat: setDeviceFormat } = device;
  const accountFormat = accountOddsFormat(held);
  useEffect(() => {
    if (accountFormat !== null && accountFormat !== deviceFormat) setDeviceFormat(accountFormat);
  }, [accountFormat, deviceFormat, setDeviceFormat]);

  const oddsFormat = useMemo<OddsFormatValue>(() => {
    if (!flagOn) return { format: narrowFormat(deviceFormat, false), setFormat: setDeviceFormat, available: true };
    if (!scope) return { format: deviceFormat, setFormat: setDeviceFormat, available: true };
    if (!held || !shown) return { format: deviceFormat, setFormat: () => {}, available: false };
    const setFormat = (next: OddsFormat) => {
      // The account holds no format yet: the device value is what shows, so it changes too.
      if (accountFormat === null) setDeviceFormat(next);
      update({ odds_format: next });
    };
    const format = overrides.odds_format ?? accountFormat ?? deviceFormat;
    return { format, setFormat, available: true };
  }, [flagOn, scope, held, shown, accountFormat, overrides.odds_format, deviceFormat, setDeviceFormat, update]);

  const value = useMemo<ProfileValue>(() => {
    if (!scope) return OFF;
    return {
      active: true,
      status: shown ? 'ready' : failed ? 'error' : 'loading',
      profile: shown,
      update,
      reload,
      saveError: saveError?.scope === scope ? saveError.message : null,
      dollarView,
    };
  }, [scope, shown, failed, update, reload, saveError, dollarView]);

  return (
    <ProfileContext value={value}>
      <OddsFormatContext value={oddsFormat}>
        <DollarViewContext value={Boolean(scope) && dollarView}>{children}</DollarViewContext>
      </OddsFormatContext>
    </ProfileContext>
  );
}

export function useProfile(): ProfileValue {
  return use(ProfileContext);
}

/**
 * F08: true while the profile document on screen says Clear Mode. The server answers `clear` only while the
 * `clear_mode` flag is on and the plan includes it, so this holds no rule of its own.
 */
export function useClearMode(): boolean {
  return use(ProfileContext).profile?.display_mode === 'clear';
}

/** For component tests (F11's Settings panel): provides a fixed profile value. */
export const ProfileContextForTests = ProfileContext;

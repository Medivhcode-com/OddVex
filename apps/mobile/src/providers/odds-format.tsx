import AsyncStorage from '@react-native-async-storage/async-storage';
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';

import type { OddsFormat } from '@/utils/format';
import { isOddsFormat } from '@/utils/profile';

export const ODDS_FORMAT_KEY = 'oddvex.odds-format';

export type OddsFormatValue = {
  format: OddsFormat;
  setFormat: (format: OddsFormat) => void;
  /** False while the account's profile is loading or could not be loaded: the choice cannot be saved, so it is not offered. */
  available: boolean;
};

/** Provided twice: by the device store below, and again by `ProfileProvider` for everything inside it. */
export const OddsFormatContext = createContext<OddsFormatValue>({ format: 'american', setFormat: () => {}, available: true });

/**
 * Holds the odds format and persists it on the device. Defaults to American until the stored value is read.
 * It keeps whichever of the three formats was stored; `ProfileProvider` narrows implied % to American while the
 * `profile_settings` flag is off, and replaces this value with the account's once the account holds one.
 */
export function OddsFormatProvider({ children }: { children: ReactNode }) {
  const [format, setFormatState] = useState<OddsFormat>('american');

  useEffect(() => {
    let active = true;
    AsyncStorage.getItem(ODDS_FORMAT_KEY).then(
      (stored) => {
        if (active && isOddsFormat(stored)) setFormatState(stored);
      },
      () => {
        // Storage is unavailable. The default stays in effect for this session.
      },
    );
    return () => {
      active = false;
    };
  }, []);

  const setFormat = useCallback((next: OddsFormat) => {
    setFormatState(next);
    AsyncStorage.setItem(ODDS_FORMAT_KEY, next).catch(() => {
      // The choice still applies for this session; it just will not survive a restart.
    });
  }, []);

  const value = useMemo(() => ({ format, setFormat, available: true }), [format, setFormat]);
  return <OddsFormatContext value={value}>{children}</OddsFormatContext>;
}

export function useOddsFormat(): OddsFormatValue {
  return use(OddsFormatContext);
}

/**
 * Pure rules for the synced profile (P0.4). The server holds the document; these decide which copy a client keeps
 * and what it sends. No odds math: a format only picks which field of an API price is printed.
 */
import type { Profile, ProfileUpdate } from '@/api/types';
import type { OddsFormat } from '@/utils/format';

export const ODDS_FORMATS: readonly OddsFormat[] = ['american', 'decimal', 'implied_probability'];

export function isOddsFormat(value: unknown): value is OddsFormat {
  return typeof value === 'string' && (ODDS_FORMATS as readonly string[]).includes(value);
}

/** While the `profile_settings` flag is off only American and Decimal exist, as before: a stored implied % reads as American. */
export function narrowFormat(format: OddsFormat, profileFlagOn: boolean): OddsFormat {
  return !profileFlagOn && format === 'implied_probability' ? 'american' : format;
}

/**
 * An installed build can receive a value added later (a second display mode, another odds format). It reads as the
 * default and is never sent back: a client only ever sends the fields the user changed. For the odds format the
 * default is null, "not chosen", so the device's own format stays on screen.
 */
export function normaliseProfile(doc: Profile): Profile {
  return {
    ...doc,
    odds_format: isOddsFormat(doc.odds_format) ? doc.odds_format : null,
    // `clear` is F08's Clear Mode; the server answers it only while Clear Mode is available.
    display_mode: doc.display_mode === 'clear' ? 'clear' : 'standard',
    plan_mode: doc.plan_mode === 'on' ? 'on' : 'off',
  };
}

/**
 * The odds format the account holds, or null while nobody has chosen one on any client. The server records only an
 * explicit choice: a row created by a state, a book, a unit size or a quiet has `odds_format` null. This, never the
 * version, decides whether the account's format replaces the device's: the shown format and the device store follow
 * the account only once this is not null.
 */
export function accountOddsFormat(doc: Profile | null): OddsFormat | null {
  return doc && isOddsFormat(doc.odds_format) ? doc.odds_format : null;
}

/**
 * Which document to keep: the one that arrived, unless its version is strictly lower than the one held. Two answers
 * with the same version come from the same stored row, and the later one is the fresher (a quiet whose end has passed,
 * or a sportsbook the data provider no longer lists, changes the answer without a new version).
 */
export function newerProfile(held: Profile | null, incoming: Profile): Profile {
  return held !== null && incoming.version < held.version ? held : incoming;
}

/** The document shown: the server's, with the changes still on their way laid over it field by field. */
export function withPending(held: Profile, pending: ProfileUpdate): Profile {
  return { ...held, ...pending };
}

/**
 * The whole list to send when one sportsbook switch is flipped. Built from the freshest document held when the switch
 * is pressed, so a book added on another device and already read here is kept. The list is replaced as a whole on the
 * server (last write wins), so two devices flipping different books at the same moment can still lose one change.
 */
export function withBook(books: readonly string[], key: string, on: boolean): string[] {
  const rest = books.filter((book) => book !== key);
  return on ? [...rest, key] : rest;
}

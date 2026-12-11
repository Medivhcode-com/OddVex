/**
 * Pure rules for the synced profile (P0.4). The server holds the document; these decide which copy a client keeps,
 * which odds format is shown and what a form sends. No odds math: a format only picks which field of an API price is
 * printed.
 */
import type { Schemas } from "@oddvex/types";
import type { OddsFormat } from "@/lib/format";

export const PROFILE_FLAG = "profile_settings";

export type Profile = Schemas["ProfileSettingsOut"];
export type ProfileOptions = Schemas["ProfileSettingsOptionsOut"];
/** Only the fields the user changed: a field sent with a stale value would overwrite a newer one. */
export type ProfileUpdate = Partial<Pick<Schemas["ProfileSettingsUpdate"], "state" | "books_held" | "odds_format" | "unit_size" | "dollar_view" | "display_mode">>;
export type DisplayMode = "standard" | "clear";

/**
 * What the app shell read for the signed-in user. `off`: the flag is off or nobody is signed in, so nothing was read.
 * `error`: the flag is on but the profile could not be read.
 */
export type ProfileLoad = { state: "off" } | { state: "ready"; profile: Profile } | { state: "error" };

export const ODDS_FORMATS: readonly OddsFormat[] = ["american", "decimal", "implied_probability"];

export function isOddsFormat(value: unknown): value is OddsFormat {
  return typeof value === "string" && (ODDS_FORMATS as readonly string[]).includes(value);
}

/** The `ov_odds` cookie as a format. Implied % is accepted only while the flag is on; anything unknown is American. */
export function cookieFormat(value: string | undefined, flagOn: boolean): OddsFormat {
  if (!isOddsFormat(value)) return "american";
  return !flagOn && value === "implied_probability" ? "american" : value;
}

/**
 * A value a later build added (a second display mode, another odds format) reads as the default and is never sent
 * back: a client only ever sends the fields the user changed. For the odds format the default is null, "not chosen",
 * so the browser's own format stays on screen.
 */
export function normaliseProfile(doc: Profile): Profile {
  return {
    ...doc,
    odds_format: isOddsFormat(doc.odds_format) ? doc.odds_format : null,
    // `clear` is F08's Clear Mode; the server answers it only while Clear Mode is available.
    display_mode: doc.display_mode === "clear" ? "clear" : "standard",
    plan_mode: doc.plan_mode === "on" ? "on" : "off",
  };
}

/**
 * Which document to keep: the one that arrived, unless its version is strictly lower than the one held. Two answers
 * with the same version come from the same stored row, and the later one is the fresher (a quiet whose end has passed,
 * or a sportsbook the data provider no longer lists, changes the answer without a new version).
 */
export function newerProfile(held: Profile | null, incoming: Profile): Profile {
  return held !== null && incoming.version < held.version ? held : incoming;
}

/**
 * The odds format the account holds, or null while nobody has chosen one on any client. The server records only an
 * explicit choice: a row created by a state, a book, a unit size or a quiet has `odds_format` null. This, never the
 * version, decides whether the account's format replaces the browser's: the shown format and the `ov_odds` cookie
 * follow the account only once this is not null.
 */
export function accountOddsFormat(doc: Profile | null): OddsFormat | null {
  return doc && isOddsFormat(doc.odds_format) ? doc.odds_format : null;
}

/**
 * The odds format the app shows, and whether the choice can be changed. The cookie while the flag is off (two
 * formats) or nobody is signed in; the cookie while the account holds no choice (`accountOddsFormat` null), so
 * switching the flag on, or saving another setting, does not overwrite a browser's choice; the account's once it
 * holds one. While the profile could not be read the cookie is shown and the choice is not offered: it could not be
 * saved.
 */
export function activeOddsFormat({ flagOn, load, cookie }: { flagOn: boolean; load: ProfileLoad; cookie: string | undefined }): {
  format: OddsFormat;
  available: boolean;
} {
  const device = cookieFormat(cookie, flagOn);
  if (!flagOn || load.state === "off") return { format: device, available: true };
  if (load.state === "error") return { format: device, available: false };
  return { format: accountOddsFormat(load.profile) ?? device, available: true };
}

function sameBooks(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((key) => b.includes(key));
}

/**
 * What a Save sends: the fields the user edited whose value differs from the document held now. Never the whole
 * form, so a form left open while another device changed a different field cannot put that field back.
 */
export function profileChanges(held: Profile, edits: ProfileUpdate): ProfileUpdate {
  const out: ProfileUpdate = {};
  if (edits.state !== undefined && edits.state !== held.state) out.state = edits.state;
  if (edits.books_held !== undefined && !sameBooks(edits.books_held, held.books_held)) out.books_held = edits.books_held;
  if (edits.odds_format !== undefined && edits.odds_format !== held.odds_format) out.odds_format = edits.odds_format;
  if (edits.unit_size !== undefined && edits.unit_size !== held.unit_size) out.unit_size = edits.unit_size;
  if (edits.display_mode !== undefined && edits.display_mode !== held.display_mode) out.display_mode = edits.display_mode;
  return out;
}

/**
 * The display mode the page renders (F08): `clear` only when the document the page shows (the server's, with the
 * changes still on their way laid over it) says so. Anything else, no document included, is `standard`. The server
 * answers `clear` only while the `clear_mode` flag is on and the plan includes it, so this holds no rule of its own.
 */
export function displayModeOf(shown: Profile | null): DisplayMode {
  return shown?.display_mode === "clear" ? "clear" : "standard";
}

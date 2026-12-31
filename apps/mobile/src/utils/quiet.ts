import type { QuietMode } from '@/api/types';

/**
 * Quiet Mode (F11): the wording, the route list and the small pure rules shared by the provider, the gate, the banner and
 * the Settings panel. The API is what silences a quiet user (P0.6's suppression hook); this decides only which screens
 * the app replaces with the paused screen, and what it says. The wording matches the web app's `lib/quiet.ts`.
 */

// ------------------------------------------------------------------------------------------------ wording
export const QUIET_TITLE = 'Quiet Mode';
export const QUIET_BANNER = 'Quiet Mode is on. Current prices, lines and alerts are paused until you end it.';
export const QUIET_PLAN_BANNER = 'Quiet Mode is on. Plan Mode started this break.';
export const QUIET_PAUSED_TITLE = 'Paused during Quiet Mode';
export const QUIET_PAUSED_TEXT =
  'This screen shows current prices, lines or betting opportunities, so it is hidden while Quiet Mode is on. Your bets, records, settings and help are still here.';
export const QUIET_END_ACTION = 'End Quiet Mode';
export const QUIET_BETS_ACTION = 'Your bets';
export const QUIET_END_QUESTION = 'End Quiet Mode now? Current prices, lines and alerts come back.';
export const QUIET_KEEP_ACTION = 'Keep it on';
export const QUIET_END_ONLY = 'Quiet Mode is on.';
export const QUIET_ENDED = 'Quiet Mode is off.';
export const QUIET_NOT_CHANGED = 'Quiet Mode was not changed. Try again.';
export const QUIET_NOT_LOADED = 'Quiet Mode could not be loaded. Try again.';
export const QUIET_OFF_STATUS = 'Off';
export const QUIET_LOADING = 'Checking Quiet Mode';

/**
 * The Settings sentences about what a break does. They follow P0.6's rules as built: game-start, final-score and other
 * notifications that come due during a break are dropped, not sent later (OQ-45); price and line-move alerts are not
 * evaluated and are checked again when the break ends; the two account emails a user asks for still arrive (OQ-46);
 * prices are withheld only from a signed-in viewer (OQ-49). `quiet.test.ts` pins them, so a change to those rules
 * fails visibly.
 */
export const QUIET_SETTINGS_TEXT: readonly string[] = [
  'Take a break from betting markets.',
  'While Quiet Mode is on and you are signed in, OddVex hides current prices, lines and opportunity screens, and sends you no alerts or other notifications.',
  'Game alerts, bet results and other notifications that come due during the break are not sent later.',
  'Price and line alerts wait, and are checked again when the break ends.',
  'Emails you ask for, such as a password reset, still arrive.',
  'Your bets, records, settings and help stay available.',
  'It stays on until you end it.',
];

/** "On since Mar 14", from the API's timestamp with the app's usual date format. */
export function quietSince(since: string | null, formatDay: (iso: string) => string): string {
  return since ? `On since ${formatDay(since)}` : 'On';
}

/** "It ends Mar 19." for a plan's break with an end; empty without one. */
export function quietEnds(until: string | null, formatDay: (iso: string) => string): string {
  return until ? `It ends ${formatDay(until)}.` : '';
}

// ------------------------------------------------------------------------------------------------ the routes
export type QuietRoute = { kind: 'hidden' } | { kind: 'kept'; reason: string };

const HIDDEN: QuietRoute = { kind: 'hidden' };
const kept = (reason: string): QuietRoute => ({ kind: 'kept', reason });
const COMMUNITY_KEPT = "Community records; during a break the API leaves out other members' pending picks (OQ-49).";
const ACCOUNT = 'Account controls.';

/**
 * Every route file under `src/app` except the layouts, by its path without the extension. A hidden route wraps its
 * screen in `<QuietGate>`, so while Quiet Mode is on the screen never mounts and fetches nothing; a kept route stays
 * reachable and shows the banner. `app/quiet-routes.test.tsx` fails for a route file that is not listed here, so a
 * screen added later is classified before it ships. Navigation entries stay, so the tabs do not move during a break
 * (OQ-102).
 */
export const QUIET_ROUTES: Readonly<Record<string, QuietRoute>> = {
  '(tabs)/(games)/index': HIDDEN,
  '(tabs)/(games)/event/[id]': HIDDEN,
  '(tabs)/(games)/community/index': HIDDEN,
  '(tabs)/(props)/props': HIDDEN,
  '(tabs)/(props)/player/[id]': HIDDEN,
  '(tabs)/(tools)/value': HIDDEN,
  '(tabs)/(tools)/parlay': HIDDEN,
  // F01 Check My Bet: each leg's fair price and the best price available now.
  '(tabs)/(tracker)/check': HIDDEN,
  // F13 market search: it exists to open current market pages (OQ-110).
  '(tabs)/(games)/search': HIDDEN,
  '(tabs)/(games)/assistant': kept('Support stays reachable: market questions get the paused reply, and the market examples are left out.'),
  '(tabs)/(games)/notifications': kept('Your own inbox and alert rules; during a break the API withholds every current price on them.'),
  '(tabs)/(games)/community/guidelines': kept(COMMUNITY_KEPT),
  '(tabs)/(games)/community/leaderboard': kept(COMMUNITY_KEPT),
  '(tabs)/(games)/community/picks/[id]': kept(COMMUNITY_KEPT),
  '(tabs)/(games)/community/profile': kept(COMMUNITY_KEPT),
  '(tabs)/(games)/community/profiles/[handle]': kept(COMMUNITY_KEPT),
  '(tabs)/(settings)/settings': kept('Account controls, and the one place a break is ended.'),
  '(tabs)/(tools)/tools': kept('Calculators work only on the numbers you type.'),
  '(tabs)/(tracker)/tracker': kept('Your own bets and records.'),
  '(tabs)/(tracker)/log-bet': kept('Your own bets and records.'),
  '(tabs)/(tracker)/analytics': kept('Your own bets and records.'),
  // Added by F02, F03 and F05; the web app keeps the same pages under /app/tracker.
  '(tabs)/(tracker)/inbox': kept('Your own bets and records: what your sync accounts imported, and corrections you confirm.'),
  '(tabs)/(tracker)/leak-report': kept('Your own bets and records: what your placed bets cost; during a break the API answers with the paused report (P0.6).'),
  '(tabs)/(tracker)/records': kept('Your own bets and records.'),
  // F15 bet tags: your own labels on your own bets, and their results; the web app keeps /app/tracker/tags too.
  '(tabs)/(tracker)/tags': kept('Your own bets and records: the labels you gave your bets and their results.'),
  // F12 open scorecards: past records; the screen says when the API withheld them.
  '(tabs)/(tools)/scorecards': kept('Past records of the value method, not current prices; during a break the API withholds every figure and record (OQ-106).'),
  // F14 Import-First Setup: account setup from the user's own bets; it shows no prices, lines or opportunities.
  welcome: kept('Account setup from your own bets: suggested sportsbooks, teams to follow and a usual stake, with no prices.'),
  login: kept(ACCOUNT),
  signup: kept(ACCOUNT),
  'forgot-password': kept(ACCOUNT),
  'reset-password': kept(ACCOUNT),
  'verify-email': kept(ACCOUNT),
};

// ------------------------------------------------------------------------------------------------ the rules
/** What the app knows about Quiet Mode: nothing asked (flag off, signed out), the first read under way, an answer, or a failure. */
export type QuietStatus = 'off' | 'loading' | 'ready' | 'error';

/** Quiet Mode is on for this viewer: an answer was read and it says so. Off, loading, an error or no answer is not paused. */
export function quietOn(status: QuietStatus, quiet: QuietMode | null): boolean {
  return status === 'ready' && quiet !== null && quiet.on;
}

/** What the gate in front of a hidden screen renders: the paused screen, the loading indicator, or the screen. */
export function quietGateShows(status: QuietStatus, quiet: QuietMode | null): 'paused' | 'loading' | 'screen' {
  if (quietOn(status, quiet)) return 'paused';
  // Only the first read: a later failed read keeps the last answer (see QuietProvider), and an error shows the screen,
  // whose hooked answers the API withholds anyway.
  if (status === 'loading') return 'loading';
  return 'screen';
}

/** The profile document's quiet object (P0.4), which the Settings panel uses while `quiet_mode` is off. */
export type ProfileQuiet = { on: boolean; source?: 'user' | 'plan' | null };

/**
 * Which Quiet Mode panel Settings shows:
 * - `full`: the switch, while `quiet_mode` is on and the user's state was read;
 * - `loading`: the switch disabled while the first read is under way;
 * - `error`: the switch disabled with the "could not be loaded" text, while on and the read failed;
 * - `end_only`: the profile says the user's own break is running and Quiet Mode itself was not read (the flag is off, or
 *   the read failed), so it can still be ended: ending never needs the flag or that read;
 * - `none`: nothing, the screen as before F11.
 */
export function quietPanelKind(status: QuietStatus, profileQuiet: ProfileQuiet | null): 'full' | 'loading' | 'error' | 'end_only' | 'none' {
  if (status === 'ready') return 'full';
  if (status === 'loading') return 'loading';
  const ownBreak = profileQuiet?.on === true && profileQuiet.source === 'user';
  if (ownBreak) return 'end_only';
  if (status === 'error') return 'error';
  return 'none';
}

/** What the banner shows: the user's own break (with End Quiet Mode), a plan's break, or nothing. */
export function quietBannerKind(status: QuietStatus, quiet: QuietMode | null): 'own' | 'plan' | null {
  if (!quietOn(status, quiet) || quiet === null) return null;
  return quiet.own_break ? 'own' : 'plan';
}

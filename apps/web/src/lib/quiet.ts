import type { Schemas } from "@oddvex/types";

/**
 * Quiet Mode (F11): the wording, the screen lists and the small pure rules shared by the server guard, the provider, the
 * banner and the Settings panel. The API is what silences a quiet user (P0.6's suppression hook); this decides only which
 * screens the web app replaces with the paused screen, and what it says.
 */

export const QUIET_FLAG = "quiet_mode";

export type QuietMode = Schemas["QuietModeOut"];

/** What a read of `GET /v1/me/quiet` gave: nothing asked (flag off, signed out), an answer, or a failure. */
export type QuietLoad = { state: "off" } | { state: "ready"; quiet: QuietMode } | { state: "error" };

/** Where the banner and the paused screen send someone who wants to end a break: the Settings confirm step. */
export const QUIET_END_HREF = "/app/settings?quiet=end";

// --------------------------------------------------------------------------------------------- wording
export const QUIET_TITLE = "Quiet Mode";
export const QUIET_BANNER = "Quiet Mode is on. Current prices, lines and alerts are paused until you end it.";
export const QUIET_PLAN_BANNER = "Quiet Mode is on. Plan Mode started this break.";
export const QUIET_PAUSED_TITLE = "Paused during Quiet Mode";
export const QUIET_PAUSED_TEXT =
  "This screen shows current prices, lines or betting opportunities, so it is hidden while Quiet Mode is on. Your bets, records, settings and help are still here.";
export const QUIET_END_ACTION = "End Quiet Mode";
export const QUIET_BETS_ACTION = "Your bets";
export const QUIET_HELP_ACTION = "Get help";
export const QUIET_END_QUESTION = "End Quiet Mode now? Current prices, lines and alerts come back.";
export const QUIET_KEEP_ACTION = "Keep it on";
export const QUIET_END_ONLY = "Quiet Mode is on.";
export const QUIET_NOT_CHANGED = "Quiet Mode was not changed. Try again.";
export const QUIET_NOT_LOADED = "Quiet Mode could not be loaded. Try again.";
export const QUIET_OFF_STATUS = "Off";

/**
 * The Settings sentences about what a break does. They follow P0.6's rules as built: game-start, final-score and other
 * notifications that come due during a break are dropped, not sent later (OQ-45); price and line-move alerts are not
 * evaluated and are checked again when the break ends; the two account emails a user asks for still arrive (OQ-46);
 * prices are withheld only from a signed-in viewer (OQ-49). `quiet.test.ts` pins them, so a change to those rules
 * fails visibly.
 */
export const QUIET_SETTINGS_TEXT: readonly string[] = [
  "Take a break from betting markets.",
  "While Quiet Mode is on and you are signed in, OddVex hides current prices, lines and opportunity screens, and sends you no alerts or other notifications.",
  "Game alerts, bet results and other notifications that come due during the break are not sent later.",
  "Price and line alerts wait, and are checked again when the break ends.",
  "Emails you ask for, such as a password reset, still arrive.",
  "Your bets, records, settings and help stay available.",
  "It stays on until you end it.",
];

/** "On since Mar 14", from the API's timestamp with the app's usual date format. */
export function quietSince(since: string | null, formatDay: (iso: string) => string): string {
  return since ? `On since ${formatDay(since)}` : "On";
}

/** "It ends Mar 19." for a plan's break with an end; empty without one. */
export function quietEnds(until: string | null, formatDay: (iso: string) => string): string {
  return until ? `It ends ${formatDay(until)}.` : "";
}

// ------------------------------------------------------------------------------------------- the screens
/** A path, as in `FLAGGED_PATHS`: the exact path, and with `prefix` every path under it too. */
export type QuietPath = { path: string; prefix?: boolean };
export type QuietKeptPath = QuietPath & { reason: string };

/**
 * Screens whose purpose is current prices, lines or betting opportunities. While Quiet Mode is on each is replaced by the
 * paused screen before it fetches anything (its page starts with the `quietPaused()` guard; `quiet-screens.test.ts`
 * checks both). Navigation entries stay, so the menu does not move during a break (OQ-102).
 */
export const QUIET_HIDDEN_PATHS: readonly QuietPath[] = [
  { path: "/app" },
  { path: "/app/games", prefix: true },
  { path: "/app/odds" },
  { path: "/app/props", prefix: true },
  { path: "/app/value" },
  { path: "/app/parlay" },
  { path: "/app/community" },
  // F01 Check My Bet: each leg's fair price and the best price available now.
  { path: "/app/check" },
  // F13 market search: it exists to open current market pages (OQ-110).
  { path: "/app/search" },
];

const OUTSIDE_APP = "Outside the signed-in app; shows no current prices (the sample board is fixed, fictional data).";
const COMMUNITY_KEPT = "Community records; during a break the API leaves out other members' pending picks (OQ-49).";

/** Every other page, with the reason it stays reachable during a break. A page in neither list fails `quiet-screens.test.ts`. */
export const QUIET_KEPT_PATHS: readonly QuietKeptPath[] = [
  { path: "/app/tracker", prefix: true, reason: "Your own bets and records." },
  { path: "/app/alerts", reason: "Your own alert rules and inbox; during a break the API withholds every current price on them." },
  { path: "/app/tools", reason: "Calculators work only on the numbers you type." },
  { path: "/app/assistant", reason: "Support stays reachable: market questions get the paused reply, and the market examples are left out." },
  { path: "/app/settings", reason: "Account controls, and the one place a break is ended." },
  { path: "/app/admin", prefix: true, reason: "Administrator tools." },
  // F12 open scorecards: past records, and the page itself says when the API withheld them.
  { path: "/app/scorecards", prefix: true, reason: "Past records of the value method, not current prices; during a break the API withholds every figure and record (OQ-106)." },
  // F14 Import-First Setup: account setup from the user's own bets; it shows no prices, lines or opportunities.
  { path: "/app/welcome", reason: "Account setup from your own bets: suggested sportsbooks, teams to follow and a usual stake, with no prices." },
  { path: "/app/community/guidelines", reason: COMMUNITY_KEPT },
  { path: "/app/community/leaderboard", reason: COMMUNITY_KEPT },
  { path: "/app/community/picks", prefix: true, reason: COMMUNITY_KEPT },
  { path: "/app/community/profiles", prefix: true, reason: COMMUNITY_KEPT },
  { path: "/app/community/settings", reason: COMMUNITY_KEPT },
  { path: "/login", reason: "Account controls." },
  { path: "/signup", reason: "Account controls." },
  { path: "/forgot-password", reason: "Account controls." },
  { path: "/reset-password", reason: "Account controls." },
  { path: "/verify-email", reason: "Account controls." },
  { path: "/design", reason: "The design reference page; fixed sample content." },
  { path: "/", reason: OUTSIDE_APP },
  { path: "/about", reason: OUTSIDE_APP },
  { path: "/ai", reason: OUTSIDE_APP },
  { path: "/bet-tracking", reason: OUTSIDE_APP },
  { path: "/blog", prefix: true, reason: OUTSIDE_APP },
  { path: "/contact", reason: OUTSIDE_APP },
  { path: "/download", reason: OUTSIDE_APP },
  { path: "/features", reason: OUTSIDE_APP },
  { path: "/help", reason: OUTSIDE_APP },
  { path: "/methodology", reason: OUTSIDE_APP },
  { path: "/odds-comparison", reason: OUTSIDE_APP },
  { path: "/player-props", reason: OUTSIDE_APP },
  { path: "/pricing", reason: OUTSIDE_APP },
  { path: "/privacy", reason: OUTSIDE_APP },
  { path: "/responsible-gambling", reason: "Support: the helpline and responsible-gambling resources." },
  { path: "/terms", reason: OUTSIDE_APP },
];

/** Whether `pathname` is covered by `entry`. A trailing slash is ignored. */
export function quietPathMatches(entry: QuietPath, pathname: string): boolean {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  return entry.path === path || (entry.prefix === true && path.startsWith(`${entry.path}/`));
}

/** Whether the screen at `pathname` is one Quiet Mode hides. */
export function isQuietHiddenPath(pathname: string): boolean {
  return QUIET_HIDDEN_PATHS.some((entry) => quietPathMatches(entry, pathname));
}

// --------------------------------------------------------------------------------------------- the rules
/** Quiet Mode is on for this viewer: an answer was read and it says so. Off, an error or no answer is not paused. */
export function quietOn(load: QuietLoad): boolean {
  return load.state === "ready" && load.quiet.on;
}

/** Whether two answers differ in anything a screen shows; the provider refreshes the page when they do. */
export function quietChanged(held: QuietLoad, next: QuietMode): boolean {
  if (held.state !== "ready") return true;
  const a = held.quiet;
  return a.on !== next.on || a.own_break !== next.own_break || a.plan_break !== next.plan_break || a.since !== next.since || a.until !== next.until || a.source !== next.source;
}

/**
 * Orders the provider's background reads against the changes it takes. A read that started before the latest change
 * answers with the state before that change, so its answer is stale and must be dropped; otherwise a slow read (the tab
 * becoming visible) could undo the switch the user just moved. `changed()` records a change; `started()` is called as a
 * read starts and returns whether that read is still current.
 */
export function quietReadOrder(): { changed: () => void; started: () => () => boolean } {
  let changes = 0;
  return {
    changed: () => {
      changes += 1;
    },
    started: () => {
      const at = changes;
      return () => at === changes;
    },
  };
}

/** The profile document's quiet object (P0.4), which the Settings panel uses while `quiet_mode` is off. */
export type ProfileQuiet = { on: boolean; source?: "user" | "plan" | null };

/**
 * Which Quiet Mode panel Settings shows:
 * - `full`: the switch, while `quiet_mode` is on and the user's state was read;
 * - `error`: the switch disabled with the "could not be loaded" text, while on and the read failed;
 * - `end_only`: the profile says the user's own break is running and Quiet Mode itself was not read (the flag is off, or
 *   the read failed), so it can still be ended: ending never needs the flag or that read;
 * - `none`: nothing, the screen as before F11.
 */
export function quietPanelKind(flagIsOn: boolean, load: QuietLoad, profileQuiet: ProfileQuiet | null): "full" | "error" | "end_only" | "none" {
  if (flagIsOn && load.state === "ready") return "full";
  // Ending never needs the flag or the read: when either is missing and the profile says the user's own break runs, offer it.
  if (profileQuiet?.on === true && profileQuiet.source === "user") return "end_only";
  if (flagIsOn && load.state === "error") return "error";
  return "none";
}

/** What the banner shows on a screen at `pathname`; null for no banner (off, or a hidden screen showing the paused screen). */
export function quietBannerKind(load: QuietLoad, pathname: string): "own" | "plan" | null {
  if (load.state !== "ready" || !load.quiet.on || isQuietHiddenPath(pathname)) return null;
  return load.quiet.own_break ? "own" : "plan";
}

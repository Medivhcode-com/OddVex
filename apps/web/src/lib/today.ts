import type { Schemas } from "@oddvex/types";

/**
 * Today (F04), the web side. The API builds every card by its fixed rules and says whether this
 * account refreshes the screen by itself (`refresh`); nothing here decides what a card is, and
 * no number is computed here. Pure, so it can be tested without a browser (`today.test.ts`).
 */
export type Today = Schemas["TodayOut"];
export type TodayCard = Today["cards"][number];

/**
 * The cookie that remembers the game or player last opened on this browser. Its value is tied
 * to the account that opened it (`<user id>|event:<id>`), so whoever signs in next on the same
 * browser, however the earlier session ended, never gets someone else's research card.
 */
export const RESEARCH_COOKIE = "ov_last_research";
export const RESEARCH_MAX_AGE_SECONDS = 60 * 60 * 24 * 30;
const RESEARCH = /^(event|player):[A-Za-z0-9_.-]{1,64}$/;
const USER_ID = /^[A-Za-z0-9_-]{1,64}$/;

/** The cookie value for `research` (`event:<id>` or `player:<id>`) opened by `userId`, or null. */
export function researchCookieValue(userId: string, research: string): string | null {
  return USER_ID.test(userId) && RESEARCH.test(research) ? `${userId}|${research}` : null;
}

/** The research reference in the cookie when it was written for `userId`; null otherwise. */
export function researchFor(cookie: string | null | undefined, userId: string | null | undefined): string | null {
  if (!cookie || !userId) return null;
  const at = cookie.indexOf("|");
  if (at < 0) return null;
  const owner = cookie.slice(0, at);
  const research = cookie.slice(at + 1);
  return owner === userId && RESEARCH.test(research) ? research : null;
}

/**
 * The API path of the Today screen for this visitor, or null when it is not shown: the `today`
 * flag is off (then `/app` is exactly what it was before F04) or nobody is signed in.
 */
export function todayPath(flags: Record<string, boolean>, user: { id: string } | null, cookie?: string | null): string | null {
  if (flags.today !== true || !user) return null;
  const research = researchFor(cookie, user.id);
  return research ? `/v1/me/today?research=${encodeURIComponent(research)}` : "/v1/me/today";
}

export type MoreLink = { key: "settlements" | "watchlist" | "alerts"; text: string; href: string };

/** What the panel shows around the cards: the plain sentence when nothing needs attention, and "N more" links. */
export function todayView(body: Today): { message: string | null; cards: TodayCard[]; more: MoreLink[] } {
  const more: MoreLink[] = [];
  const { settlements, watchlist, alerts } = body.more;
  if (settlements > 0) more.push({ key: "settlements", text: `${settlements} more in the tracker`, href: "/app/tracker" });
  if (watchlist > 0) more.push({ key: "watchlist", text: `${watchlist} more followed ${watchlist === 1 ? "game" : "games"}`, href: "/app/games" });
  if (alerts > 0) more.push({ key: "alerts", text: `${alerts} more ${alerts === 1 ? "alert" : "alerts"} reached`, href: "/app/alerts" });
  return { message: body.message ?? null, cards: body.cards, more };
}

export type Timers = {
  setInterval: (callback: () => void, ms: number) => unknown;
  clearInterval: (id: unknown) => void;
};

const browserTimers: Timers = {
  setInterval: (callback, ms) => setInterval(callback, ms),
  clearInterval: (id) => clearInterval(id as ReturnType<typeof setInterval>),
};

/**
 * Live refresh, the paid part of Today: one fetch every `interval_seconds` while `isActive()`
 * (the tab is visible and the viewer has not paused it). With `refresh.live` false nothing is
 * scheduled at all: the screen is fetched when it opens or comes back into view. Returns the
 * function that stops it.
 */
export function scheduleRefresh(
  refresh: Today["refresh"],
  options: { isActive: () => boolean; tick: () => void; timers?: Timers },
): () => void {
  const seconds = refresh.interval_seconds;
  if (!refresh.live || !seconds || seconds <= 0) return () => {};
  const timers = options.timers ?? browserTimers;
  const id = timers.setInterval(() => {
    if (options.isActive()) options.tick();
  }, seconds * 1000);
  return () => timers.clearInterval(id);
}

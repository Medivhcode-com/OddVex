import type { Schemas } from "@oddvex/types";

/**
 * Market search (F13): the pure helpers of the web page. The API does all the matching; the
 * page sends the phrase in a POST body and renders the answer. Nothing here reads a phrase.
 */
export type SearchResult = Schemas["SearchResultOut"];
export type SearchChoice = Schemas["SearchChoiceOut"];
export type SearchRefine = Schemas["SearchRefineOut"];

/** As the API takes them: at most 500 characters, which the responsible-gambling checks read in full. */
export const MAX_QUERY_LENGTH = 500;

const ID = /^[A-Za-z0-9_.:-]{1,80}$/;

const isId = (value: unknown): value is string => typeof value === "string" && ID.test(value);

/**
 * A choice's `refine` as the page posts it back (a JSON string from the choice's button), or
 * null when it is not one: any other key, a value that is not an id, or more than two teams.
 * Two team ids stay a list, in order.
 */
export function parseRefine(value: unknown): SearchRefine | null {
  if (typeof value !== "string" || value.length > 1_000) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(value);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return null;
  const record = parsed as Record<string, unknown>;
  if (Object.keys(record).some((key) => !["player_id", "team_id", "event_id"].includes(key))) return null;
  const { player_id: playerId = null, team_id: teamId = [], event_id: eventId = null } = record;
  if (playerId !== null && !isId(playerId)) return null;
  if (eventId !== null && !isId(eventId)) return null;
  if (!Array.isArray(teamId) || teamId.length > 2 || !teamId.every(isId)) return null;
  return { player_id: playerId, team_id: [...teamId], event_id: eventId };
}

/** The request body: the phrase and the pins, two team pins as a list. */
export function searchBody(q: string, refine: SearchRefine | null): { q: string; player_id: string | null; team_id: string[]; event_id: string | null } {
  return { q, player_id: refine?.player_id ?? null, team_id: [...(refine?.team_id ?? [])], event_id: refine?.event_id ?? null };
}

/**
 * Whether `href` is a page a search answer may open: a market page of OddVex, built by the API
 * from catalogue ids and a market key. Anything else is never followed.
 */
export function isMarketHref(href: unknown): href is string {
  return typeof href === "string" && /^\/app\/(props|games)\/[A-Za-z0-9_.:%-]{1,240}\?market=[a-z0-9_]{1,60}$/.test(href);
}

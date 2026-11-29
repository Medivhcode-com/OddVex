import type { Schemas } from "@oddvex/types";

/**
 * "May this user use feature X?" on the web: the server's answer, read from the account's
 * `GET /v1/me/entitlements` document. The rule lives in the API (`oddvex_api.entitlements`),
 * the same code the API's own routes ask, so this never looks at the plan or a flag and holds
 * no rule of its own. It is for showing or hiding an entry point; the API still enforces.
 *
 * It fails closed: no document (signed out, still loading, the read failed), a feature the
 * document does not have, or anything that is not exactly `enabled: true` is "no".
 *
 * It answers for accounts. A signed-out visitor has no document, so this says "no", as the API's
 * `require_entitlement` does (401 to every visitor). A feature the API opens to signed-out visitors
 * (`ent.check()`, the free column) must not have its visitor entry point hidden with this.
 *
 * For a feature used in one league at a time, pass the league: a pass for that league can make
 * the answer there differ from the account-wide one (`by_league`).
 */
export type EntitlementsDocument = Schemas["EntitlementsOut"];
export type EntitlementAnswer = { enabled: boolean; limit: number | null };

const NO: EntitlementAnswer = { enabled: false, limit: null };

/** `record[key]` only when `record` is an object that has `key` itself (not `constructor` and the like). */
function own(record: unknown, key: string): unknown {
  if (record === null || typeof record !== "object") return undefined;
  return Object.prototype.hasOwnProperty.call(record, key) ? (record as Record<string, unknown>)[key] : undefined;
}

/** The server's answer for `feature`, with its numeric allowance (`null`: none, or not enabled). */
export function entitlementOf(document: EntitlementsDocument | null | undefined, feature: string, league?: string): EntitlementAnswer {
  const entry = own(own(document, "features"), feature);
  const inLeague = league === undefined ? undefined : own(own(entry, "by_league"), league);
  const answer = inLeague ?? entry;
  if (own(answer, "enabled") !== true) return NO;
  const limit = own(answer, "limit");
  return { enabled: true, limit: typeof limit === "number" ? limit : null };
}

/** True only when the server said this account may use `feature` (in `league`, when given). */
export function mayUse(document: EntitlementsDocument | null | undefined, feature: string, league?: string): boolean {
  return entitlementOf(document, feature, league).enabled;
}

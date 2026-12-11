/**
 * The API paths of opportunity surfaces (P0.6): the operations the API marks with `x-oddvex-surface` in
 * `services/api/openapi.json`. A request to one carries the session token when the app holds one, so the API's
 * suppression hook knows the viewer and can leave the market out for a user in Quiet Mode. The API reads that token
 * leniently on its public routes: a stale token is an anonymous viewer, never a 401, so sending it cannot sign anyone
 * out. The same list as the web app's `src/lib/surface-paths.ts`; both are tested against the OpenAPI document.
 */
const SURFACE_PATHS: readonly RegExp[] = [
  /^\/v1\/events(\/[^/]+(\/odds|\/line-history)?)?$/,
  /^\/v1\/players\/[^/]+(\/props)?$/,
  /^\/v1\/props$/,
  /^\/v1\/value$/,
  /^\/v1\/watchlist(\/events)?$/,
  /^\/v1\/alerts(\/(?!evaluate$)[^/]+)?$/,
  /^\/v1\/community\/(feed|picks(\/[^/]+)?)$/,
  /^\/v1\/assistant\/query$/,
  /^\/v1\/check-my-bet$/,
  /^\/v1\/leak-report(\/breakdown)?$/,
  /^\/v1\/me\/today$/,
  /^\/v1\/explain$/,
  /^\/v1\/scorecards\/[^/]+\/series\/[^/]+(\/records)?$/,
];

/** Whether `path` (with or without a query string) is an opportunity surface of the API. */
export function isSurfacePath(path: string): boolean {
  const bare = path.split('?', 1)[0];
  return SURFACE_PATHS.some((pattern) => pattern.test(bare));
}

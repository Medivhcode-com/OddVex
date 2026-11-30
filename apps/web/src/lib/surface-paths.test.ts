import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { isSurfacePath } from "./surface-paths";

type Operation = { "x-oddvex-surface"?: string };
const DOCUMENT = path.resolve(__dirname, "../../../../services/api/openapi.json");
const openapi = JSON.parse(readFileSync(DOCUMENT, "utf8")) as { paths: Record<string, Record<string, Operation>> };

/** Every path of an operation the API marks as an opportunity surface, with sample ids. */
function surfacePaths(): string[] {
  const found: string[] = [];
  for (const [template, item] of Object.entries(openapi.paths)) {
    if (Object.values(item).some((operation) => typeof operation === "object" && operation["x-oddvex-surface"])) {
      found.push(template.replace(/\{[^}]+\}/g, "evt_nba_1"));
    }
  }
  return found;
}

describe("isSurfacePath", () => {
  it("matches every operation the API marks with x-oddvex-surface", () => {
    const paths = surfacePaths();
    expect(paths.length).toBeGreaterThanOrEqual(15);
    for (const surface of paths) expect(isSurfacePath(surface), surface).toBe(true);
  });

  it("matches nothing the API does not mark", () => {
    const marked = new Set(surfacePaths());
    for (const template of Object.keys(openapi.paths)) {
      const sample = template.replace(/\{[^}]+\}/g, "evt_nba_1");
      if (!marked.has(sample)) expect(isSurfacePath(sample), sample).toBe(false);
    }
    for (const other of ["/v1/flags", "/v1/meta", "/v1/leagues", "/v1/bets", "/v1/players", "/v1/events/x/y/odds"]) {
      expect(isSurfacePath(other), other).toBe(false);
    }
  });

  it("ignores the query string", () => {
    expect(isSurfacePath("/v1/value?league=nba&min_edge=0.01")).toBe(true);
    expect(isSurfacePath("/v1/meta?x=/v1/value")).toBe(false);
  });
});

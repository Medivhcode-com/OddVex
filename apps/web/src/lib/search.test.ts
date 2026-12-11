import { describe, expect, it } from "vitest";
import { isMarketHref, parseRefine, searchBody } from "./search";

describe("parseRefine", () => {
  it("keeps two team ids as a list, in order", () => {
    const refine = parseRefine(JSON.stringify({ player_id: null, team_id: ["team_a", "team_b"], event_id: null }));
    expect(refine).toEqual({ player_id: null, team_id: ["team_a", "team_b"], event_id: null });
  });
  it("accepts a player or a game choice", () => {
    expect(parseRefine(JSON.stringify({ player_id: "plr_nba_hct_1", team_id: [], event_id: null }))?.player_id).toBe("plr_nba_hct_1");
    expect(parseRefine(JSON.stringify({ player_id: null, team_id: ["team_nba_hct"], event_id: "evt_nba_20260315_2" }))?.event_id).toBe("evt_nba_20260315_2");
  });
  it("refuses anything else", () => {
    for (const value of [
      "",
      "not json",
      "[]",
      "null",
      JSON.stringify({ player_id: "a", extra: 1 }),
      JSON.stringify({ team_id: ["a", "b", "c"] }),
      JSON.stringify({ team_id: "a" }),
      JSON.stringify({ player_id: "has space" }),
      JSON.stringify({ event_id: 5 }),
      JSON.stringify({ player_id: "x".repeat(81) }),
    ]) {
      expect(parseRefine(value), value).toBeNull();
    }
    expect(parseRefine(undefined)).toBeNull();
  });
});

describe("searchBody", () => {
  it("sends the phrase and every pin, two teams as a list", () => {
    expect(searchBody("Riverton Lakeside spread", { player_id: null, team_id: ["a", "b"], event_id: null })).toEqual({
      q: "Riverton Lakeside spread",
      player_id: null,
      team_id: ["a", "b"],
      event_id: null,
    });
    expect(searchBody("tidewell points", null)).toEqual({ q: "tidewell points", player_id: null, team_id: [], event_id: null });
  });
});

describe("isMarketHref", () => {
  it("accepts only a market page of OddVex", () => {
    expect(isMarketHref("/app/props/plr_nba_hct_1?market=points")).toBe(true);
    expect(isMarketHref("/app/games/evt_nba_20260316_3?market=spread")).toBe(true);
    for (const href of ["https://example.test/app/props/x?market=points", "//evil.test/app/props/x?market=points", "/app/props/x", "/app/tracker?market=points", "/app/props/x?market=points&q=tidewell", "javascript:alert(1)", null]) {
      expect(isMarketHref(href), String(href)).toBe(false);
    }
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";

// `lib/api.ts` is server code; the marker package only exists to keep it out of the browser bundle.
vi.mock("server-only", () => ({}));
const redirect = vi.fn((href: string) => {
  throw new Error(`NEXT_REDIRECT ${href}`);
});
vi.mock("next/navigation", () => ({ redirect: (href: string) => redirect(href), notFound: vi.fn() }));
const flags = vi.fn(async (): Promise<Record<string, boolean>> => ({ market_search: true }));
vi.mock("@/lib/flags", () => ({ getFlags: () => flags(), flagOn: (all: Record<string, boolean>, key: string) => all[key] === true }));
const api = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, api: (...args: unknown[]) => api(...args) };
});

const { ApiError } = await import("@/lib/api");
const { searchMarkets } = await import("@/lib/search-actions");

const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
};
const start = { seq: 0, q: "" };
const choose = {
  status: "choose",
  reason: "entity",
  explanation: "More than one player is named Tidewell. They differ by team, league and position. Choose one.",
  recognised: [],
  unrecognised: [],
  target: null,
  choices: [],
  truncated: false,
};

beforeEach(() => {
  api.mockReset();
  redirect.mockClear();
  flags.mockImplementation(async () => ({ market_search: true }));
});

describe("searchMarkets", () => {
  it("posts the phrase and the pins as a JSON body, two team ids intact", async () => {
    api.mockResolvedValueOnce(choose);
    const refine = JSON.stringify({ player_id: null, team_id: ["team_a", "team_b"], event_id: null });
    const state = await searchMarkets(start, form({ q: "Riverton Lakeside spread", answered: "Riverton Lakeside spread", refine }));
    expect(api).toHaveBeenCalledWith("/v1/search/markets", {
      method: "POST",
      body: { q: "Riverton Lakeside spread", player_id: null, team_id: ["team_a", "team_b"], event_id: null },
      auth: true,
    });
    expect(state).toEqual({ seq: 1, q: "Riverton Lakeside spread", result: choose });
  });

  it("never puts the phrase in a URL", async () => {
    api.mockResolvedValueOnce(choose);
    await searchMarkets(start, form({ q: "tidewell points" }));
    const [path, options] = api.mock.calls[0] as [string, { query?: unknown }];
    expect(path).toBe("/v1/search/markets");
    expect(options.query).toBeUndefined();
  });

  it("opens the market's page for a resolved answer", async () => {
    api.mockResolvedValueOnce({ ...choose, status: "resolved", reason: "player_market", target: { kind: "player_market", market: "points", market_label: "Points", href: "/app/props/plr_nba_hct_1?market=points", player: null, event: null } });
    await expect(searchMarkets(start, form({ q: "Evander Tidewell points" }))).rejects.toThrow("NEXT_REDIRECT /app/props/plr_nba_hct_1?market=points");
    expect(redirect).toHaveBeenCalledWith("/app/props/plr_nba_hct_1?market=points");
  });

  it("does not follow a target that is not a market page", async () => {
    const odd = { ...choose, status: "resolved", reason: "player_market", target: { kind: "player_market", market: "points", market_label: "Points", href: "https://example.test/", player: null, event: null } };
    api.mockResolvedValueOnce(odd);
    const state = await searchMarkets(start, form({ q: "Evander Tidewell points" }));
    expect(redirect).not.toHaveBeenCalled();
    expect(state.result).toEqual(odd);
  });

  it("drops a choice when the phrase was edited after it was offered", async () => {
    api.mockResolvedValueOnce(choose);
    const refine = JSON.stringify({ player_id: "plr_nba_hct_1", team_id: [], event_id: null });
    await searchMarkets(start, form({ q: "rookwood", answered: "tidewell points", refine }));
    expect(api.mock.calls[0][1].body).toEqual({ q: "rookwood", player_id: null, team_id: [], event_id: null });
  });

  it("refuses a choice that is not one, and makes no call", async () => {
    const state = await searchMarkets(start, form({ q: "tidewell", answered: "tidewell", refine: "{\"team_id\":[\"a\",\"b\",\"c\"]}" }));
    expect(state.error).toBe("This choice is no longer available. Search again.");
    expect(api).not.toHaveBeenCalled();
  });

  it("makes no call while the flag is off", async () => {
    flags.mockImplementation(async () => ({}));
    const state = await searchMarkets(start, form({ q: "tidewell points" }));
    expect(state.error).toBe("Search is not available.");
    expect(api).not.toHaveBeenCalled();
  });

  it("shows the API's own message for a refusal", async () => {
    api.mockRejectedValueOnce(new ApiError(422, "invalid_choice", "This choice is no longer available. Search again."));
    expect((await searchMarkets(start, form({ q: "tidewell" }))).error).toBe("This choice is no longer available. Search again.");
    api.mockRejectedValueOnce(new ApiError(429, "rate_limited", "Too many requests. Try again in 30 seconds."));
    expect((await searchMarkets(start, form({ q: "tidewell" }))).error).toBe("Too many requests. Try again in 30 seconds.");
  });

  it("asks for a phrase instead of sending an empty one", async () => {
    expect((await searchMarkets(start, form({ q: "   " }))).error).toBe("Type a player or a team and a market.");
    expect(api).not.toHaveBeenCalled();
  });
});

// F07: every figure on the wired web screens is explainable in explanation mode.
// Each page is rendered as the server renders it, with the API answers below, and the HTML
// is read with `unexplainedDigits`: a digit outside an explainable figure, an exemption, a
// time or a chart axis fails the test. Ids must be unique, so one tap opens one figure.
import { renderToStaticMarkup } from "react-dom/server";
import { createElement, type ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OddsFormatProvider } from "@/components/app/odds-format";
import { explainHref, unexplainedDigits } from "@/lib/explain";
import type { Profile } from "@/lib/profile";

vi.mock("server-only", () => ({}));

const answers = vi.hoisted(() => ({ byPath: new Map<string, unknown>(), queries: [] as { path: string; query: unknown }[] }));
const flagState = vi.hoisted(() => ({ flags: {} as Record<string, boolean> }));
const userState = vi.hoisted(() => ({ user: null as unknown }));

vi.mock("@/lib/api", async () => {
  const query = (path: string, q?: Record<string, unknown>) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(q ?? {})) if (value !== undefined && value !== null) params.set(key, String(value));
    const text = params.toString();
    return text ? `${path}?${text}` : path;
  };
  class ApiError extends Error {
    constructor(
      public status: number,
      public code: string,
    ) {
      super(code);
    }
  }
  const api = async (path: string, init?: { query?: Record<string, unknown> }) => {
    answers.queries.push({ path, query: init?.query ?? {} });
    if (!answers.byPath.has(path)) throw new ApiError(404, `no answer for ${path}`);
    const answer = answers.byPath.get(path);
    return structuredClone(typeof answer === "function" ? answer(init?.query ?? {}) : answer);
  };
  return { api, apiOrNull: async (path: string, init?: { query?: Record<string, unknown> }) => (answers.byPath.has(path) ? api(path, init) : null), withQuery: query, ApiError };
});
vi.mock("@/lib/flags", () => ({
  getFlags: async () => flagState.flags,
  flagOn: (flags: Record<string, boolean>, key: string) => flags[key] === true,
  requireFlag: async () => flagState.flags,
}));
vi.mock("@/lib/session", () => ({ currentUser: async () => userState.user }));
vi.mock("@/lib/watchlist", () => ({ getWatchlist: async () => [], watchId: () => null }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push() {}, replace() {}, refresh() {}, back() {}, prefetch() {} }),
  usePathname: () => "/app",
  useSearchParams: () => new URLSearchParams(),
  notFound: () => {
    throw new Error("notFound");
  },
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
  unstable_rethrow: () => {},
}));

const price = (american: number, decimal: number) => ({ american, decimal, fractional: "5/4", implied_probability: Number((1 / decimal).toFixed(4)) });
const team = (id: string, name: string) => ({ id, name, abbreviation: id.toUpperCase().slice(0, 3) });
const book = (key: string, name: string) => ({ key, name });
const PROVENANCE = { as_of: "2026-03-14T19:30:00Z", inputs: {}, calls: [], fields: {}, carrier: "x", tag: "t" };
const event = {
  id: "e1",
  league: "nba",
  status: "upcoming",
  start_time: "2026-03-15T00:00:00Z",
  home_team: team("bos", "Boston"),
  away_team: team("nyk", "New York"),
};
const player = { id: "p1", name: "Sam Guard", league: "nba", position: "G", jersey_number: 7, prop_markets: ["points", "rebounds"], team: team("bos", "Boston") };

function valueRow(index: number) {
  return {
    event,
    market: index === 0 ? "spread" : "total",
    outcome_key: index === 0 ? "home" : "over",
    outcome_name: index === 0 ? "Boston" : "Over",
    line: index === 0 ? -3.5 : 221.5,
    best_price: price(125 + index, 2.25 + index / 100),
    sportsbook: book("b1", "Book One"),
    books_in_consensus: 4,
    consensus_probability: 0.4561,
    breakeven_probability: 0.4444,
    edge: 0.0263,
    last_updated: "2026-03-14T19:29:00Z",
    stale_after_seconds: 600,
    provenance: PROVENANCE,
  };
}

function propRow(market: string) {
  return {
    event,
    player,
    market,
    consensus_line: 24.5,
    best_over: { price: price(-105, 1.952), sportsbook: book("b1", "Book One") },
    best_under: { price: price(-115, 1.87), sportsbook: book("b2", "Book Two") },
    l10_hit_rate: 0.6,
    l10_over_count: 6,
    l10_sample: 10,
    provenance: PROVENANCE,
  };
}

function analysis() {
  const results = ["over", "under", "push"] as const;
  return {
    as_of: "2026-03-14T19:30:00Z",
    data_mode: "synthetic",
    caveat: "Past games describe the past.",
    market: "points",
    available_markets: ["points", "rebounds"],
    window: "10",
    split: "all",
    player,
    opponent: team("nyk", "New York"),
    next_event: event,
    consensus_line: 24.5,
    hit_rate: { line: 24.5, line_source: "consensus", over_count: 6, under_count: 3, pushes: 1, sample_size: 10, rate: 0.6667, ci_low: 0.3542, ci_high: 0.8794 },
    averages: { window: 25.3, season: 24.1, home: 26.2, away: 23.4, vs_opponent: 27.5 },
    game_log: Array.from({ length: 12 }, (_, i) => ({
      date: `2026-02-${String(i + 10).padStart(2, "0")}`,
      event_id: `g${i}`,
      is_home: i % 2 === 0,
      opponent: team(`t${i}`, `Team ${String.fromCharCode(65 + i)}`),
      result: results[i % 3],
      value: 18 + i,
    })),
    offers: [
      { sportsbook: book("b1", "Book One"), line: 24.5, over: price(-105, 1.952), under: price(-115, 1.87), status: "open", is_best_over: true, is_best_under: false, is_stale: false, last_updated: "2026-03-14T19:28:00Z" },
      { sportsbook: book("b2", "Book Two"), line: 25.5, over: price(110, 2.1), under: price(-140, 1.714), status: "open", is_best_over: false, is_best_under: true, is_stale: true, last_updated: "2026-03-14T18:10:00Z" },
    ],
    provenance: PROVENANCE,
  };
}

function analytics() {
  const row = (key: string, label: string, n: number) => ({ key, label, bets: n, staked: n * 25, profit: n * 3.5 - 10, roi: 0.0412 * n, win_rate: 0.52 });
  return {
    settled_count: 48,
    average_stake: 23.75,
    average_odds: price(-104, 1.962),
    by_month: [row("2026-01", "January 2026", 20), row("2026-02", "February 2026", 28)],
    by_weekday: [row("mon", "Monday", 11), row("sat", "Saturday", 37)],
    by_odds_band: [row("fav", "Favourites", 30), row("dog", "Underdogs", 18)],
    stake_distribution: [
      { key: "lt10", label: "Under $10", bets: 12, staked: 84 },
      { key: "10to50", label: "$10 to $50", bets: 36, staked: 1056 },
    ],
    current_streak: { kind: "win", length: 3 },
    longest_win_streak: 6,
    longest_loss_streak: 4,
    clv: {
      sample: 31,
      average: 0.0123,
      share_beating_close: 0.58,
      buckets: [
        { key: "neg", label: "Below the close", count: 13 },
        { key: "pos", label: "Above the close", count: 18 },
      ],
    },
    note: "Analytics describe bets you tracked.",
    sample_note: "Under 50 settled bets: one or two results move these numbers a lot.",
    streak_note: null,
    provenance: null,
  };
}

function bet(index: number, status: "pending" | "settled") {
  const settled = status === "settled";
  return {
    id: `bet${status}${index}`,
    bet_type: "straight",
    status,
    sport: "nba",
    sportsbook: "Book One",
    source: "manual",
    odds_source: "legs",
    stake: 20 + index,
    combined_decimal_odds: 1.909,
    combined_price: price(-110, 1.909),
    potential_payout: 38.18 + index,
    potential_profit: 18.18 + index,
    payout: settled ? 38.18 + index : null,
    profit: settled ? 18.18 + index : null,
    result: settled ? "won" : null,
    clv: settled ? 0.0213 : null,
    placed_at: "2026-03-01T18:00:00Z",
    settled_at: settled ? "2026-03-02T04:00:00Z" : null,
    created_at: "2026-03-01T18:00:00Z",
    updated_at: "2026-03-01T18:00:00Z",
    legs: [
      {
        id: `leg${status}${index}`,
        position: 0,
        market: "spread",
        selection: "Boston",
        line: -3.5,
        price: price(-110, 1.909),
        closing_price: settled ? price(-118, 1.847) : null,
        clv: settled ? 0.0213 : null,
        league: "nba",
        event_id: "e1",
        event_label: "New York at Boston",
        result: settled ? "won" : null,
      },
    ],
    provenance: null,
  };
}

function summary() {
  const row = (key: string, n: number) => ({ key, bets: n, staked: n * 20, profit: n * 2.5 - 4, roi: 0.0375 });
  return {
    totals: { settled_count: 2, pending_count: 1, pending_exposure: 20, staked: 41, profit: 37.36, roi: 0.9112, wins: 2, losses: 0, pushes: 0, avg_clv: 0.0213, clv_sample: 2 },
    by_sport: [row("nba", 2)],
    by_market: [row("spread", 2)],
    by_sportsbook: [row("Book One", 2)],
    by_bet_type: [row("straight", 2)],
    timeline: [
      { date: "2026-03-02", cumulative_profit: 18.18 },
      { date: "2026-03-03", cumulative_profit: 37.36 },
    ],
    note: "Results you enter yourself are self-reported.",
    provenance: null,
  };
}

const USER = { id: "u1", email: "a@example.invalid", display_name: "A", role: "user", age_confirmed_at: "2026-01-01T00:00:00Z", created_at: "2026-01-01T00:00:00Z" };

async function render(page: Promise<ReactElement | null | undefined>): Promise<string> {
  const element = await page;
  return renderToStaticMarkup(element as ReactElement);
}

/** F08: the page inside the provider that holds a synthetic profile document in Clear Mode, as the app shell renders it. */
async function renderClear(page: Promise<ReactElement | null | undefined>): Promise<string> {
  const profile = {
    version: 1,
    updated_at: null,
    state: "unknown",
    books_held: [],
    odds_format: null,
    unit_size: null,
    display_mode: "clear",
    quiet: { on: false, source: null, since: null, until: null },
    plan_mode: "off",
  } as Profile;
  return renderToStaticMarkup(
    createElement(
      OddsFormatProvider,
      // The child goes in createElement's third argument, which the props type does not see.
      { cookie: undefined, flagOn: true, load: { state: "ready", profile } } as Parameters<typeof OddsFormatProvider>[0],
      (await page) as ReactElement,
    ),
  );
}

function ids(html: string): string[] {
  return [...html.matchAll(/data-explain-id="([^"]+)"/g)].map((m) => m[1].replaceAll("&amp;", "&").replaceAll("&quot;", '"'));
}

function expectCovered(html: string, atLeast: number) {
  expect(unexplainedDigits(html)).toEqual([]);
  const all = ids(html);
  expect(all.length).toBeGreaterThanOrEqual(atLeast);
  expect(new Set(all).size).toBe(all.length);
}

beforeEach(() => {
  answers.byPath.clear();
  answers.queries.length = 0;
  flagState.flags = { tap_to_explain: true, value_screen: true, props: true, tracker_analytics: true };
  userState.user = null;
  answers.byPath.set("/v1/leagues", [{ key: "nba", name: "NBA", sport: "basketball", has_draw: false, markets: ["moneyline"], prop_markets: ["points"] }]);
});

describe("the value screen in explanation mode", () => {
  it("explains every figure of each card and table row, and asks for provenance", async () => {
    answers.byPath.set("/v1/value", {
      as_of: "2026-03-14T19:30:00Z",
      caveat: "Prices move.",
      data_mode: "synthetic",
      method: "Edge is the consensus probability times the decimal price, minus 1.",
      min_edge: 0,
      rows: [valueRow(0), valueRow(1)],
    });
    const { default: ValuePage } = await import("@/app/app/value/page");
    const html = await render(ValuePage({ searchParams: Promise.resolve({ explain: "1" }) }));
    // Two rows, two views each (card and table), six figures per view at least.
    expectCovered(html, 2 * 2 * 6);
    expect(ids(html).some((id) => id.startsWith("value-card:e1:spread:home:-3.5|edge"))).toBe(true);
    expect(answers.queries.find((q) => q.path === "/v1/value")?.query).toMatchObject({ provenance: true });
  });
});

describe("the value screen's figure links", () => {
  it("name the figures that explanation mode explains, one for one", async () => {
    // As the API answers: provenance only when asked for it.
    answers.byPath.set("/v1/value", (query: { provenance?: boolean }) => ({
      as_of: "2026-03-14T19:30:00Z",
      caveat: "Prices move.",
      data_mode: "synthetic",
      method: "Edge is the consensus probability times the decimal price, minus 1.",
      min_edge: 0,
      rows: [valueRow(0), valueRow(1)].map((row) => (query.provenance ? row : { ...row, provenance: null })),
    }));
    const { default: ValuePage } = await import("@/app/app/value/page");
    const taggedIds = (html: string, tag: string) =>
      [...html.matchAll(new RegExp(`<${tag} [^>]*data-explain-id="([^"]+)"`, "g"))].map((m) => m[1].replaceAll("&amp;", "&").replaceAll("&quot;", '"'));
    // Without explanations every figure is a link to `?explain=<its id>` on this screen.
    const plain = await render(ValuePage({ searchParams: Promise.resolve({}) }));
    const links = taggedIds(plain, "a");
    expect(links.length).toBeGreaterThanOrEqual(2 * 2 * 6);
    expect(links).toEqual(ids(plain));
    const hrefs = [...plain.matchAll(/<a [^>]*data-explain-id="[^"]+"[^>]*>/g)].map((m) => m[0].match(/ href="([^"]*)"/)![1].replaceAll("&amp;", "&"));
    expect(hrefs).toEqual(links.map((id) => explainHref("/app/value", id)));
    // Following the first link: the same figures, each a button that opens its explanation.
    const explained = await render(ValuePage({ searchParams: Promise.resolve({ explain: links[0] }) }));
    expect(taggedIds(explained, "button")).toEqual(links);
    expect(taggedIds(explained, "a")).toEqual([]);
  });
});

describe("the props board in explanation mode", () => {
  it("explains the line, both best prices and the last-10 rate of each row", async () => {
    answers.byPath.set("/v1/props", [propRow("points"), propRow("rebounds")]);
    const { default: PropsPage } = await import("@/app/app/props/page");
    const html = await render(PropsPage({ searchParams: Promise.resolve({ explain: "1" }) }));
    expectCovered(html, 2 * 4);
    expect(answers.queries.find((q) => q.path === "/v1/props")?.query).toMatchObject({ provenance: true });
  });
});

describe("the prop analyzer in explanation mode", () => {
  it("explains the hit rate, averages, offers and the game log", async () => {
    answers.byPath.set("/v1/players/p1/props", analysis());
    const { default: PropAnalyzerPage } = await import("@/app/app/props/[playerId]/page");
    const html = await render(PropAnalyzerPage({ params: Promise.resolve({ playerId: "p1" }), searchParams: Promise.resolve({ explain: "1" }) }));
    expectCovered(html, 12 + 2 * 3);
    expect(ids(html).some((id) => id.endsWith("|game_log[*].value") || id.includes("game_log["))).toBe(true);
  });
});

describe("the tracker with the flag on", () => {
  it("explains the summary, the breakdowns and each bet's figures", async () => {
    userState.user = USER;
    answers.byPath.set("/v1/bets/summary", summary());
    answers.byPath.set("/v1/bets", (query: { status?: string }) => (query.status === "settled" ? [bet(0, "settled"), bet(1, "settled")] : [bet(0, "pending")]));
    answers.byPath.set("/v1/sportsbooks", [book("b1", "Book One")]);
    const { default: TrackerPage } = await import("@/app/app/tracker/page");
    const html = await render(TrackerPage({ searchParams: Promise.resolve({}) }));
    expectCovered(html, 20);
  });
});

describe("tracker analytics with the flag on", () => {
  it("explains every figure on the page", async () => {
    userState.user = USER;
    answers.byPath.set("/v1/bets/analytics", analytics());
    const { default: TrackerAnalyticsPage } = await import("@/app/app/tracker/analytics/page");
    const html = await render(TrackerAnalyticsPage());
    expectCovered(html, 20);
  });
});

describe("figures with no value of their own in Clear Mode (F08)", () => {
  it("are named by their label and the words on screen, on the tracker and the prop analyzer (WCAG 2.5.3)", async () => {
    userState.user = USER;
    answers.byPath.set("/v1/bets/summary", summary());
    answers.byPath.set("/v1/bets", (query: { status?: string }) => (query.status === "settled" ? [bet(0, "settled")] : [bet(0, "pending")]));
    answers.byPath.set("/v1/sportsbooks", [book("b1", "Book One")]);
    answers.byPath.set("/v1/players/p1/props", analysis());
    const { default: TrackerPage } = await import("@/app/app/tracker/page");
    const { default: PropAnalyzerPage } = await import("@/app/app/props/[playerId]/page");
    const tracker = await renderClear(TrackerPage({ searchParams: Promise.resolve({}) }));
    const analyzer = await renderClear(PropAnalyzerPage({ params: Promise.resolve({ playerId: "p1" }), searchParams: Promise.resolve({}) }));
    expect(tracker).toContain('<span class="sr-only">Cumulative profit over time: </span>Explain this line');
    expect(analyzer).toMatch(/<span class="sr-only">[^<]+ game log: <\/span>Explain these bars/);
    // No figure keeps a name that ends where its value would be.
    for (const html of [tracker, analyzer]) expect(html).not.toMatch(/aria-label="[^"]*: "/);
  });
});

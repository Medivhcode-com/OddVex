import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Bet tags (F15), flag off on the web: the tracker page asks the API exactly what it asked
 * before F15 (the same `/v1/bets` queries, no `/v1/bet-tags` read, no entitlement read for
 * tags). The page's data loading runs for real; only the API, the session, the flags and the
 * leagues are stood in for.
 */
const calls: { path: string; query?: Record<string, unknown> }[] = [];
let flags: Record<string, boolean> = {};
const TAG = "0123456789abcdef0123456789abcdef";
const DELETED = "fedcba9876543210fedcba9876543210";
/** What the stand-in API answers for the entitlements and the tag list (an Error is thrown). */
let entitlementsAnswer: unknown = null;
let tagsAnswer: unknown = null;

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
  notFound: () => {
    throw new Error("not found");
  },
  usePathname: () => "/app/tracker",
  useRouter: () => ({ push: () => {}, refresh: () => {} }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", () => ({ currentUser: async () => ({ id: "user_1", email: "ada@example.test" }) }));
vi.mock("@/lib/leagues", async (original) => ({ ...(await original<typeof import("@/lib/leagues")>()), getLeagues: async () => [] }));
vi.mock("@/lib/flags", () => ({
  getFlags: async () => flags,
  flagOn: (all: Record<string, boolean>, key: string) => all[key] === true,
  requireFlag: async () => flags,
}));
vi.mock("@/lib/api", () => ({
  ApiError: class extends Error {},
  api: async (path: string, options: { query?: Record<string, unknown> } = {}) => {
    calls.push({ path, query: options.query });
    if (path === "/v1/bets" && options.query?.tag !== undefined && options.query.tag !== TAG) throw new Error("404 not_found");
    if (path === "/v1/bets/summary") {
      return { totals: { settled_count: 0, pending_count: 0, pending_exposure: 0, staked: 0, profit: 0, roi: null, wins: 0, losses: 0, pushes: 0, avg_clv: null, clv_sample: 0 }, by_sport: [], by_market: [], by_sportsbook: [], by_bet_type: [], timeline: [], note: "" };
    }
    if (path === "/v1/bet-tags") {
      if (tagsAnswer instanceof Error) throw tagsAnswer;
      return tagsAnswer;
    }
    if (path === "/v1/me/stake-reminder") return null;
    if (path === "/v1/me/entitlements") {
      if (entitlementsAnswer instanceof Error) throw entitlementsAnswer;
      return entitlementsAnswer;
    }
    return [];
  },
}));

const { default: TrackerPage } = await import("@/app/app/tracker/page");

async function load(searchParams: Record<string, string> = {}) {
  calls.length = 0;
  await TrackerPage({ searchParams: Promise.resolve(searchParams) });
  return calls;
}

/** The tracker's requests in the release before F15, as `page.tsx` made them. */
const BEFORE = [
  { path: "/v1/me/stake-reminder", query: undefined },
  { path: "/v1/bets/summary", query: undefined },
  { path: "/v1/bets", query: { status: "pending", limit: 500, offset: 0 } },
  { path: "/v1/sportsbooks", query: undefined },
  { path: "/v1/sync/providers", query: undefined },
  { path: "/v1/sync/connections", query: undefined },
  { path: "/v1/bets", query: { status: "settled", limit: 50, offset: 0 } },
];

const LIMITS = { tags_per_account: 100, tags_per_bet: 5, rules_per_account: 20, name_length: 40, import_body_bytes: 64512 };
const ENTITLED = { plan: "premium", preview: true, features: { bet_tags: { enabled: true, limit: null } } };

beforeEach(() => {
  entitlementsAnswer = ENTITLED;
  tagsAnswer = { tags: [{ id: TAG, name: "Own model", bet_count: 0, created_at: "2026-02-01T00:00:00Z" }], limits: LIMITS };
});

describe("the tracker page with bet tags off", () => {
  beforeEach(() => {
    flags = {};
  });

  it("asks the API exactly what it asked before bet tags", async () => {
    const made = await load({ tag: "0123456789abcdef0123456789abcdef" });
    expect(made).toEqual(BEFORE);
  });

  it("is the same with the flag present and false", async () => {
    flags = { bet_tags: false, tracker_analytics: true };
    expect(await load()).toEqual(BEFORE);
  });
});

function betQueries(made: typeof calls) {
  return made.filter((call) => call.path === "/v1/bets").map((call) => call.query);
}

describe("the tracker page with bet tags on", () => {
  beforeEach(() => {
    flags = { bet_tags: true };
  });

  it("reads the tags and adds include_tags, and the tag a visitor picked", async () => {
    const made = await load({ tag: TAG });
    expect(made.map((call) => call.path)).toEqual(expect.arrayContaining(["/v1/me/entitlements", "/v1/bet-tags"]));
    expect(betQueries(made)).toEqual([
      { status: "pending", limit: 500, offset: 0, include_tags: true, tag: TAG },
      { status: "settled", limit: 50, offset: 0, include_tags: true, tag: TAG },
    ]);
  });

  it("drops a tag that is not the account's (deleted since) instead of failing", async () => {
    const made = await load({ tag: DELETED });
    expect(betQueries(made)).toEqual([
      { status: "pending", limit: 500, offset: 0, include_tags: true },
      { status: "settled", limit: 50, offset: 0, include_tags: true },
    ]);
  });

  it("asks mayUse first: an account whose plan leaves tags out gets the tracker without them", async () => {
    entitlementsAnswer = { plan: "free", preview: false, features: { bet_tags: { enabled: false, limit: null } } };
    const made = await load({ tag: TAG });
    expect(made.map((call) => call.path)).not.toContain("/v1/bet-tags");
    expect(betQueries(made)).toEqual([BEFORE[2].query, BEFORE[6].query]);
  });

  it("hides the tags when the entitlements or the tag list cannot be read", async () => {
    entitlementsAnswer = new Error("500");
    expect(betQueries(await load({ tag: TAG }))).toEqual([BEFORE[2].query, BEFORE[6].query]);
    entitlementsAnswer = ENTITLED;
    tagsAnswer = new Error("403 entitlement_required");
    expect(betQueries(await load({ tag: TAG }))).toEqual([BEFORE[2].query, BEFORE[6].query]);
  });
});

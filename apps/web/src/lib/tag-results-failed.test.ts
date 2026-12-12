// Bet tags (F15), fixed at integration: a failed read of the results by tag leaves a short
// line where the section would be, and the rest of the page as it is. The analytics page and
// the tags page are rendered as the server renders them, with the API answers below.
import { renderToStaticMarkup } from "react-dom/server";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

const answers = vi.hoisted(() => ({ byPath: new Map<string, unknown>() }));
const flagState = vi.hoisted(() => ({ flags: {} as Record<string, boolean> }));

vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    constructor(
      public status: number,
      public code: string,
    ) {
      super(code);
    }
  }
  const api = async (path: string) => {
    if (!answers.byPath.has(path)) throw new ApiError(404, `no answer for ${path}`);
    const answer = answers.byPath.get(path);
    if (answer instanceof Error) throw answer;
    return structuredClone(answer);
  };
  return { api, ApiError };
});
vi.mock("@/lib/flags", () => ({
  getFlags: async () => flagState.flags,
  flagOn: (flags: Record<string, boolean>, key: string) => flags[key] === true,
  requireFlag: async () => flagState.flags,
}));
vi.mock("@/lib/session", () => ({ currentUser: async () => ({ id: "u1", email: "a@example.invalid" }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push() {}, replace() {}, refresh() {}, back() {}, prefetch() {} }),
  usePathname: () => "/app/tracker",
  useSearchParams: () => new URLSearchParams(),
  notFound: () => {
    throw new Error("notFound");
  },
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
}));

const FAILED = "Couldn&#x27;t load results by tag.";
const price = (american: number, decimal: number) => ({ american, decimal, fractional: "1/1", implied_probability: Number((1 / decimal).toFixed(4)) });

function analytics() {
  const row = (key: string, label: string, n: number) => ({ key, label, bets: n, staked: n * 25, profit: n * 3.5 - 10, roi: 0.04, win_rate: 0.52 });
  return {
    settled_count: 48,
    average_stake: 23.75,
    average_odds: price(-104, 1.962),
    by_month: [row("2026-01", "January 2026", 20)],
    by_weekday: [row("mon", "Monday", 11)],
    by_odds_band: [row("fav", "Favourites", 30)],
    stake_distribution: [{ key: "lt10", label: "Under $10", bets: 12, staked: 84 }],
    current_streak: { kind: "win", length: 3 },
    longest_win_streak: 6,
    longest_loss_streak: 4,
    clv: { sample: 0, average: null, share_beating_close: null, buckets: [] },
    note: "Analytics describe bets you tracked.",
    sample_note: null,
    streak_note: null,
    provenance: null,
  };
}

const ENTITLED = {
  plan: "premium",
  preview: true,
  features: { bet_tags: { enabled: true, limit: null }, "bet_tags.rules": { enabled: true, limit: null }, "bet_tags.results": { enabled: true, limit: null } },
};
const LIMITS = { tags_per_account: 100, tags_per_bet: 5, rules_per_account: 20, name_length: 40, import_body_bytes: 64512 };
const RESULTS = { as_of: "2026-03-14T19:30:00Z", min_settled_bets: 30, tags: [], note: "Past results do not predict future results." };

async function render(page: Promise<ReactElement | null | undefined>): Promise<string> {
  return renderToStaticMarkup((await page) as ReactElement);
}

beforeEach(() => {
  answers.byPath.clear();
  answers.byPath.set("/v1/bets/analytics", analytics());
  answers.byPath.set("/v1/me/entitlements", ENTITLED);
  answers.byPath.set("/v1/bet-tags", { tags: [], limits: LIMITS });
  answers.byPath.set("/v1/bet-tags/rules", []);
});

describe("the analytics page when the results by tag cannot be read", () => {
  beforeEach(() => {
    flagState.flags = { tracker_analytics: true, bet_tags: true };
  });

  it("shows the results when they are read", async () => {
    answers.byPath.set("/v1/bet-tags/results", RESULTS);
    const { default: Page } = await import("@/app/app/tracker/analytics/page");
    const html = await render(Page());
    expect(html).toContain("Results by tag");
    expect(html).not.toContain(FAILED);
  });

  it("says so in one line and keeps the rest of the page", async () => {
    answers.byPath.set("/v1/bet-tags/results", new Error("500"));
    const { default: Page } = await import("@/app/app/tracker/analytics/page");
    const html = await render(Page());
    expect(html).toContain(FAILED);
    expect(html).toContain("Overview");
    expect(html).toContain("Analytics describe bets you tracked.");
  });

  it("reads nothing and says nothing while the flag is off", async () => {
    flagState.flags = { tracker_analytics: true };
    answers.byPath.set("/v1/bet-tags/results", new Error("500"));
    const { default: Page } = await import("@/app/app/tracker/analytics/page");
    const html = await render(Page());
    expect(html).not.toContain(FAILED);
    expect(html).not.toContain("Results by tag");
  });
});

describe("the tags page when the results by tag cannot be read", () => {
  beforeEach(() => {
    // Results show on the tags page while the analytics page is off.
    flagState.flags = { bet_tags: true };
  });

  it("says so in one line and keeps the rest of the page, instead of the error page", async () => {
    answers.byPath.set("/v1/bet-tags/results", new Error("500"));
    const { default: Page } = await import("@/app/app/tracker/tags/page");
    const html = await render(Page());
    expect(html).toContain(FAILED);
    expect(html).toContain("Your tags");
    expect(html).toContain("CSV export and import");
  });

  it("shows the results when they are read", async () => {
    answers.byPath.set("/v1/bet-tags/results", RESULTS);
    const { default: Page } = await import("@/app/app/tracker/tags/page");
    const html = await render(Page());
    expect(html).toContain("Results by tag");
    expect(html).not.toContain(FAILED);
  });
});

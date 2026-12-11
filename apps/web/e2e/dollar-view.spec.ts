import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext, Request } from "@playwright/test";
import { expect, test, type Page } from "./fixtures";
import { API, bodyShown, PASSWORD, setFlag, sidewaysOverflow, signUp } from "./helpers";

/**
 * F06 Dollar View, the "Done when" line on the web: the toggle persists in the profile and applies on the odds, value,
 * prop, tracker and calculator screens. Every amount checked is the API's own answer to the same request, read here
 * with the same account; the page must show each one, once per price. Synthetic accounts and data only.
 */
test.describe.configure({ mode: "serial" });

type Dollars = { won: number | null; cost: number | null; fair_basis: string | null; cannot_price: string | null };
type Session = { headers: Record<string, string>; patch: (body: Record<string, unknown>) => Promise<Record<string, unknown>>; get: () => Promise<Record<string, unknown>> };

async function secondSession(request: APIRequestContext, email: string): Promise<Session> {
  const response = await request.post(`${API}/v1/auth/login`, { data: { email, password: PASSWORD } });
  expect(response.ok(), "second session signs in").toBe(true);
  const headers = { authorization: `Bearer ${(await response.json()).access_token}` };
  return {
    headers,
    patch: async (body) => {
      const answer = await request.patch(`${API}/v1/me/profile`, { data: body, headers });
      expect(answer.ok(), `PATCH ${JSON.stringify(body)}`).toBe(true);
      return answer.json();
    },
    get: async () => (await request.get(`${API}/v1/me/profile`, { headers })).json(),
  };
}

/** "$1,234.56", as the web app prints an amount. */
const money = (amount: number) => `$${Math.abs(amount).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** Every restatement in an answer under a member whose name passes `keep`. */
function restatements(value: unknown, keep: (key: string) => boolean = () => true): Dollars[] {
  const found: Dollars[] = [];
  const walk = (node: unknown) => {
    if (Array.isArray(node)) return node.forEach(walk);
    if (!node || typeof node !== "object") return;
    for (const [key, item] of Object.entries(node as Record<string, unknown>)) {
      if (key.endsWith("dollars") && item && typeof item === "object") {
        if (keep(key)) found.push(item as Dollars);
      } else walk(item);
    }
  };
  walk(value);
  return found;
}

const amounts = (page: Page, scope = "main") => page.locator(`${scope} [data-testid="dollar-amounts"]:visible`);

/** The page shows one block per restatement, and the server's `won` of each. */
async function expectShown(page: Page, scope: string, answer: Dollars[]) {
  expect(answer.length, "the answer restates something").toBeGreaterThan(0);
  await expect(amounts(page, scope)).toHaveCount(answer.length);
  const text = (await page.locator(scope).first().innerText()).replace(/\s+/g, " ");
  for (const dollars of answer) {
    if (dollars.won !== null) expect(text).toContain(`win ${money(dollars.won)}`);
  }
}

async function apiGet(request: APIRequestContext, session: Session, path: string): Promise<unknown> {
  const url = `${API}${path}${path.includes("?") ? "&" : "?"}dollar_view=true`;
  const answer = await request.get(url, { headers: session.headers });
  expect(answer.ok(), url).toBe(true);
  return answer.json();
}

test.describe("Dollar View", () => {
  test.beforeAll(async ({ request }) => {
    await setFlag(request, "profile_settings", true);
    await setFlag(request, "dollar_view", true);
  });
  test.afterAll(async ({ request }) => {
    await setFlag(request, "dollar_view", false);
    await setFlag(request, "profile_settings", false);
  });

  test("the Dollar View switch persists in the profile", async ({ page, request }) => {
    const email = await signUp(page, "dollars-persist");
    const other = await secondSession(request, email);
    await page.goto("/app/settings");
    const toggle = page.getByRole("switch", { name: "Dollar View" });
    await expect(toggle).not.toBeChecked();
    const sent = page.waitForRequest((r: Request) => new URL(r.url()).pathname === "/api/ov/v1/me/profile" && r.method() === "PATCH");
    await toggle.click();
    expect((await sent).postDataJSON()).toEqual({ dollar_view: true });
    await expect(toggle).toBeChecked();
    // Another session of the account reads the stored setting, and a reload shows it.
    await expect.poll(async () => (await other.get()).dollar_view).toBe(true);
    await page.reload();
    await expect(page.getByRole("switch", { name: "Dollar View" })).toBeChecked();
    // And the other way.
    await other.patch({ dollar_view: false });
    await page.reload();
    await expect(page.getByRole("switch", { name: "Dollar View" })).not.toBeChecked();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("applies on every listed screen @desktop-only", async ({ page, request }) => {
    test.setTimeout(240_000);
    const email = await signUp(page, "dollars-screens");
    const other = await secondSession(request, email);
    // A parlay with a closing price on one leg, and a single, so the tracker shows legs and bets.
    for (const legs of [
      [
        { selection: "Fixture side A", market: "moneyline", odds: -120, closing_odds: -130 },
        { selection: "Fixture side B", market: "moneyline", odds: 145 },
      ],
      [{ selection: "Fixture side C", market: "moneyline", odds: 210 }],
    ]) {
      const made = await request.post(`${API}/v1/bets`, {
        data: { bet_type: legs.length > 1 ? "parlay" : "straight", legs, stake: 10, sportsbook: "Northline" },
        headers: other.headers,
      });
      expect(made.ok(), "fixture bet").toBe(true);
    }
    await other.patch({ dollar_view: true });

    // Odds: the best price of each game on the page.
    await expect(async () => {
      await page.goto("/app/odds");
      const leagues = (await (await request.get(`${API}/v1/leagues`)).json()) as { key: string }[];
      const events = ((await apiGet(request, other, `/v1/events?league=${leagues[0].key}`)) as { id: string; status: string }[]).filter((e) => e.status !== "final").slice(0, 12);
      const boards = await Promise.all(events.map((e) => apiGet(request, other, `/v1/events/${e.id}/odds?market=moneyline`)));
      await expectShown(page, "main", restatements(boards.map((b) => (b as { best: unknown }).best)));
    }).toPass({ timeout: 60_000 });
    await expect(page.getByTestId("dollar-caption")).toHaveText("Dollar View: amounts per $100 risked. Change it in Settings.");
    await expect(page.locator("main")).toContainText(/Fair price: consensus estimate of \d+ books, as of (?:[A-Z][a-z]{2} \d{1,2}, (?:\d{4}, )?)?\d{1,2}:\d{2} [AP]M ET/);
    let axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);

    // One game: every priced cell of the comparison, and the consensus fair price.
    const upcoming = ((await apiGet(request, other, "/v1/events?status=upcoming")) as { id: string }[])[0];
    await expect(async () => {
      await page.goto(`/app/games/${upcoming.id}`);
      const odds = (await apiGet(request, other, `/v1/events/${upcoming.id}/odds?market=moneyline`)) as { books: { status: string }[]; consensus: unknown };
      // A suspended book's row says so instead of its prices.
      await expectShown(page, "main table", restatements([odds.books.filter((b) => b.status === "open"), odds.consensus]));
    }).toPass({ timeout: 60_000 });
    // What the fair price is, said once for the consensus row, not again in each of its cells (screen readers).
    await expect(page.locator("main table tfoot").getByText(/^Fair price: consensus estimate/)).toHaveCount(1);

    // Games: the best moneyline on each card.
    await expect(async () => {
      await page.goto("/app/games");
      const events = (await apiGet(request, other, "/v1/events")) as { status: string; best_moneyline?: { home?: unknown; away?: unknown } | null }[];
      // A card shows the home and away prices (a soccer draw price is on the game page).
      const sides = events.filter((e) => e.status !== "final").map((e) => [e.best_moneyline?.away, e.best_moneyline?.home]);
      await expectShown(page, "main", restatements(sides));
    }).toPass({ timeout: 60_000 });

    // Value: each row's best price.
    await expect(async () => {
      await page.goto("/app/value");
      const screen = (await apiGet(request, other, "/v1/value?min_edge=0")) as { rows: unknown[] };
      await expectShown(page, "main", restatements(screen.rows, (key) => key === "best_price_dollars"));
    }).toPass({ timeout: 60_000 });
    axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);

    // Props: the best over and under of each row, then one player's offers.
    let player = "";
    await expect(async () => {
      await page.goto("/app/props");
      const leagues = (await (await request.get(`${API}/v1/leagues`)).json()) as { key: string }[];
      const rows = (await apiGet(request, other, `/v1/props?league=${leagues[0].key}`)) as { player: { id: string }; best_over?: unknown; best_under?: unknown }[];
      player = rows[0].player.id;
      await expectShown(page, "main", restatements(rows.map((r) => [r.best_over, r.best_under]), (key) => key === "dollars"));
    }).toPass({ timeout: 60_000 });
    await expect(async () => {
      await page.goto(`/app/props/${player}`);
      const props = (await apiGet(request, other, `/v1/players/${player}/props`)) as { offers: { status: string }[] };
      // A suspended book's row says so instead of its prices.
      await expectShown(page, "main table", restatements(props.offers.filter((o) => o.status === "open")));
    }).toPass({ timeout: 60_000 });

    // Tracker: each bet's price and each leg of the parlay (no cost: no consensus is kept).
    await page.goto("/app/tracker");
    const bets = (await apiGet(request, other, "/v1/bets?status=pending")) as { legs: unknown[]; combined_price_dollars: unknown }[];
    const shown = bets.flatMap((bet) => [bet.combined_price_dollars, ...(bet.legs.length > 1 ? restatements(bet.legs, (key) => key === "dollars") : [])]);
    await expectShown(page, "main", shown as Dollars[]);
    await expect(page.locator("main")).toContainText("Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.");

    // Calculators: the no-vig calculator with -110/-110, worked by the server.
    const calls: string[] = [];
    page.on("request", (r) => {
      if (new URL(r.url()).pathname.startsWith("/api/ov/v1/quant")) calls.push(r.url());
    });
    await page.goto("/app/tools");
    await page.getByRole("button", { name: "Remove the vig" }).click();
    const noVig = page.locator("#no-vig");
    await expect(noVig).toContainText("win $90.91");
    await expect(noVig).toContainText("Expected cost $4.55 per $100");
    await expect(noVig).toContainText("No-vig estimate from the prices you entered");
    await expect(amounts(page, "#no-vig")).toHaveCount(4);

    // Parlay: the combined price and each leg.
    await page.goto("/app/parlay");
    const add = page.getByRole("button", { name: "Add leg", exact: true });
    await add.click();
    await add.click();
    await page.getByRole("button", { name: "Calculate parlay" }).click();
    await expect(page.getByText("Combined odds per $100")).toBeVisible();
    expect(await amounts(page).count()).toBeGreaterThanOrEqual(3);
    expect(calls.length).toBeGreaterThanOrEqual(2);
    expect(calls.every((url) => url.includes("dollar_view=true"))).toBe(true);

    // With the setting off: no dollar text and no request with the parameter.
    await other.patch({ dollar_view: false });
    calls.length = 0;
    for (const path of ["/app/odds", "/app/value", "/app/props", "/app/tracker", `/app/games/${upcoming.id}`]) {
      await page.goto(path);
      await bodyShown(page);
      await expect(page.locator("main")).not.toContainText("per $100");
      await expect(page.getByTestId("dollar-amounts")).toHaveCount(0);
    }
    await page.goto("/app/tools");
    await page.getByRole("button", { name: "Remove the vig" }).click();
    await expect(page.locator("#no-vig")).toContainText("Overround");
    await expect(page.locator("#no-vig")).not.toContainText("per $100");
    expect(calls.length).toBeGreaterThanOrEqual(1);
    expect(calls.some((url) => url.includes("dollar_view"))).toBe(false);
  });
});

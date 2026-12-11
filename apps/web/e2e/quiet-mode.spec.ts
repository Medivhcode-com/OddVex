import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext, Request } from "@playwright/test";
import { expect, test, type Page } from "./fixtures";
import { API, bodyShown, setFlag, signUp } from "./helpers";

/**
 * F11 Quiet Mode, the "Done when" line on the web: with Quiet Mode on, no opportunity surface renders. Each hidden screen
 * shows the paused screen in the browser, and its server response (HTML and flight data) carries none of the page: the
 * page returned the paused screen before it fetched anything. The screens that stay reachable carry the banner. Synthetic
 * accounts and the synthetic provider only.
 */
test.describe.configure({ mode: "serial" });

const isQuietCall = (r: Request) => new URL(r.url()).pathname === "/api/ov/v1/me/quiet";

/** Each hidden screen, with a sentence only that page renders (it is checked present before the break, absent during it). */
async function hiddenScreens(request: APIRequestContext): Promise<{ path: string; marker: string }[]> {
  const events = (await (await request.get(`${API}/v1/events?status=upcoming`)).json()) as { id: string }[];
  const players = (await (await request.get(`${API}/v1/players`)).json()) as { id: string }[];
  expect(events.length, "the synthetic board has games").toBeGreaterThan(0);
  expect(players.length, "the synthetic board has players").toBeGreaterThan(0);
  return [
    { path: "/app", marker: "Welcome back, " },
    { path: "/app/games", marker: "Scores and the best moneyline on each side" },
    { path: `/app/games/${events[0].id}`, marker: "OddVex records the bet. It does not place it." },
    { path: "/app/odds", marker: "The best open price for every outcome" },
    { path: "/app/props", marker: "posted props with the consensus line" },
    { path: `/app/props/${players[0].id}`, marker: "Books can post different lines." },
    { path: "/app/value", marker: "A comparison of prices, not a prediction." },
    { path: "/app/parlay", marker: "See what a parlay pays" },
    { path: "/app/community", marker: "then create a profile" },
    // F01 Check My Bet, hidden at integration.
    { path: "/app/check", marker: "Paste a bet slip to see each leg's fair price" },
    // F13 market search, hidden at integration (OQ-110).
    { path: "/app/search", marker: "Type a player or a team and a market" },
  ];
}

/** The server's response for `path` with this browser's session: the HTML and the flight data in it. */
async function rawPage(page: Page, path: string): Promise<string> {
  const response = await page.request.get(path);
  expect(response.status(), path).toBe(200);
  return response.text();
}

async function axeSerious(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`);
}

test.describe("Quiet Mode", () => {
  test.beforeAll(async ({ request }) => {
    await setFlag(request, "suppression_hook", true);
    await setFlag(request, "quiet_mode", true);
    await setFlag(request, "community", true);
    await setFlag(request, "value_screen", true);
    await setFlag(request, "check_my_bet", true);
    await setFlag(request, "market_search", true);
  });
  test.afterAll(async ({ request }) => {
    await setFlag(request, "quiet_mode", false);
    await setFlag(request, "suppression_hook", false);
    await setFlag(request, "community", false);
    await setFlag(request, "check_my_bet", false);
    await setFlag(request, "market_search", false);
  });

  test("with Quiet Mode on, no opportunity surface renders", async ({ page, request }) => {
    await signUp(page, "quiet-on");
    const screens = await hiddenScreens(request);
    // Before the break every hidden screen renders its own content, so the checks below can fail.
    for (const { path, marker } of screens) expect(await rawPage(page, path), path).toContain(marker);

    // Start the break in Settings with the keyboard only.
    await page.goto("/app/settings");
    const toggle = page.getByRole("switch", { name: "Quiet Mode" });
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    await toggle.focus();
    const sent = page.waitForRequest((r) => isQuietCall(r) && r.method() === "PUT");
    await page.keyboard.press("Space");
    expect((await sent).postDataJSON()).toEqual({ on: true });
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await expect(page.getByRole("status").filter({ hasText: /^On since / })).toBeVisible();
    await expect(page.getByTestId("quiet-banner")).toBeVisible();

    // Every hidden screen shows the paused screen, and the server sent nothing of the page.
    for (const { path, marker } of screens) {
      await page.goto(path);
      await expect(page.getByTestId("quiet-screen"), path).toBeVisible();
      await expect(page.getByRole("heading", { name: "Paused during Quiet Mode" }), path).toBeVisible();
      await expect(page.getByText(marker), path).toHaveCount(0);
      await expect(page.getByTestId("quiet-banner"), path).toHaveCount(0);
      const raw = await rawPage(page, path);
      expect(raw, path).toContain("Paused during Quiet Mode");
      expect(raw, path).not.toContain(marker);
    }

    // Records, account controls and support stay reachable, with the banner.
    for (const path of ["/app/tracker", "/app/alerts", "/app/settings", "/app/tools"]) {
      await page.goto(path);
      await bodyShown(page);
      await expect(page.getByTestId("quiet-screen"), path).toHaveCount(0);
      await expect(page.getByTestId("quiet-banner"), path).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
    }
    await page.goto("/responsible-gambling");
    await expect(page.locator('a[href^="tel:"]:visible').first()).toBeVisible();

    // The banner's End Quiet Mode leads to the Settings confirm step; it ends nothing by itself.
    await page.goto("/app/tracker");
    await page.getByTestId("quiet-banner").getByRole("link", { name: "End Quiet Mode" }).click();
    await expect(page).toHaveURL(/\/app\/settings\?quiet=end$/);
    const confirm = page.getByTestId("quiet-confirm");
    await expect(confirm).toBeVisible();
    await expect(confirm.getByRole("button", { name: "Keep it on" })).toBeFocused();
    expect(await axeSerious(page), "Settings with the confirm step").toEqual([]);

    // Escape keeps the break on.
    await page.keyboard.press("Escape");
    await expect(confirm).toHaveCount(0);
    await expect(page.getByRole("switch", { name: "Quiet Mode" })).toHaveAttribute("aria-checked", "true");
    await expect(page).toHaveURL(/\/app\/settings$/);

    // On Settings itself the banner's End Quiet Mode opens the step too, each time it is pressed.
    for (let press = 1; press <= 2; press += 1) {
      await page.getByTestId("quiet-banner").getByRole("link", { name: "End Quiet Mode" }).click();
      await expect(page).toHaveURL(/\/app\/settings\?quiet=end$/);
      await expect(page.getByTestId("quiet-confirm"), `press ${press}`).toBeVisible();
      await expect(page.getByTestId("quiet-confirm").getByRole("button", { name: "Keep it on" })).toBeFocused();
      await page.getByTestId("quiet-confirm").getByRole("button", { name: "Keep it on" }).click();
      await expect(page.getByTestId("quiet-confirm")).toHaveCount(0);
      await expect(page).toHaveURL(/\/app\/settings$/);
    }
    await expect(page.getByRole("switch", { name: "Quiet Mode" })).toHaveAttribute("aria-checked", "true");

    // A refused end leaves the switch on and says so.
    await page.route("**/api/ov/v1/me/quiet", (route) => (route.request().method() === "PUT" ? route.fulfill({ status: 500, body: "{}" }) : route.fallback()), { times: 1 });
    await page.getByRole("switch", { name: "Quiet Mode" }).click();
    await page.getByTestId("quiet-confirm").getByRole("button", { name: "End Quiet Mode" }).click();
    await expect(page.getByText("Quiet Mode was not changed. Try again.")).toBeVisible();
    await expect(page.getByRole("switch", { name: "Quiet Mode" })).toHaveAttribute("aria-checked", "true");

    await page.goto("/app/odds");
    await expect(page.getByTestId("quiet-screen")).toBeVisible();
    expect(await axeSerious(page), "the paused screen").toEqual([]);

    // Ending it in the confirm step brings the screens back.
    await page.goto("/app/settings?quiet=end");
    const ended = page.waitForRequest((r) => isQuietCall(r) && r.method() === "PUT");
    await page.getByTestId("quiet-confirm").getByRole("button", { name: "End Quiet Mode" }).click();
    expect((await ended).postDataJSON()).toEqual({ on: false });
    await expect(page.getByRole("switch", { name: "Quiet Mode" })).toHaveAttribute("aria-checked", "false");
    await page.goto("/app/odds");
    await expect(page.getByRole("heading", { name: "Odds", exact: true })).toBeVisible();
    await expect(page.getByTestId("quiet-screen")).toHaveCount(0);
    await expect(page.getByTestId("quiet-banner")).toHaveCount(0);
  });

  test("a break started on another device shows when the tab comes back", async ({ page, request }) => {
    const email = await signUp(page, "quiet-other");
    await page.goto("/app/tracker");
    await bodyShown(page);
    await expect(page.getByTestId("quiet-banner")).toHaveCount(0);
    const login = await request.post(`${API}/v1/auth/login`, { data: { email, password: "correct-horse-battery" } });
    const headers = { authorization: `Bearer ${(await login.json()).access_token}` };
    expect((await request.put(`${API}/v1/me/quiet`, { data: { on: true }, headers })).ok()).toBe(true);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByTestId("quiet-banner")).toBeVisible();
    expect((await request.put(`${API}/v1/me/quiet`, { data: { on: false }, headers })).ok()).toBe(true);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByTestId("quiet-banner")).toHaveCount(0);
  });

  test("while the flag is off there is no Quiet Mode panel and the browser never asks", async ({ page, request }) => {
    await setFlag(request, "quiet_mode", false);
    const calls: string[] = [];
    page.on("request", (r) => {
      if (isQuietCall(r)) calls.push(`${r.method()} ${r.url()}`);
    });
    await signUp(page, "quiet-off");
    await page.goto("/app/settings");
    await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();
    await expect(page.getByRole("switch", { name: "Quiet Mode" })).toHaveCount(0);
    await expect(page.getByTestId("quiet-panel")).toHaveCount(0);
    await page.goto("/app/odds");
    await expect(page.getByRole("heading", { name: "Odds", exact: true })).toBeVisible();
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await page.goto("/app/tracker");
    await bodyShown(page);
    expect(calls).toEqual([]);
  });
});

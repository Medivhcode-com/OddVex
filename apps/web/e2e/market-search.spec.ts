import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "./fixtures";
import { bodyShown, openMoreOnPhone, setFlag, sidewaysOverflow } from "./helpers";

/**
 * Market search (F13), end to end against the real API (synthetic catalogue, seed 20260101).
 * The `market_search` flag is OFF by default; the tests that need it turn it on and always turn
 * it off again, so no other spec sees it on.
 */
test.describe.configure({ mode: "serial" });

/** Presses Tab until `target` has focus: the page is driven by keyboard only. */
async function tabTo(page: Page, target: ReturnType<Page["locator"]>, limit = 80) {
  for (let step = 0; step < limit; step += 1) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error("could not reach the element with Tab");
}

test.describe("market search with the flag on", () => {
  test.beforeAll(async ({ request }) => setFlag(request, "market_search", true));
  test.afterAll(async ({ request }) => setFlag(request, "market_search", false));

  test("a shared last name asks the user to choose, by keyboard, and the phrase never reaches a URL", async ({ page }) => {
    const urls: string[] = [];
    page.on("request", (request) => urls.push(request.url()));
    expect((await page.goto("/app/search"))?.status()).toBe(200);
    await expect(page.getByRole("heading", { level: 1, name: "Search" })).toBeVisible();
    const field = page.getByLabel("Search markets");
    await tabTo(page, field);
    await page.keyboard.type("tidewell points");
    await page.keyboard.press("Enter");

    const result = page.getByRole("heading", { level: 2, name: "Choose one" });
    await expect(result).toBeVisible();
    await expect(result).toBeFocused();
    await expect(page).toHaveURL(/\/app\/search$/);
    const main = page.getByRole("main");
    await expect(main.getByText("More than one player is named Tidewell.", { exact: false })).toBeVisible();
    const choices = main.getByRole("listitem");
    await expect(choices.first()).toContainText("Evander Tidewell");
    await expect(choices.first()).toContainText("Harbor City Tides, NBA, G");
    expect(await choices.count()).toBeGreaterThan(1);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);

    const evander = main.getByRole("link", { name: /Evander Tidewell/ });
    await tabTo(page, evander);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/app\/props\/plr_nba_hct_1\?market=points$/);
    for (const url of urls) expect(url.toLowerCase()).not.toContain("tidewell");
  });

  test("a market OddVex does not carry is said, with no link", async ({ page }) => {
    await page.goto("/app/search");
    await bodyShown(page);
    const field = page.getByLabel("Search markets");
    await tabTo(page, field);
    await page.keyboard.type("Evander Tidewell first-half points");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: "Not carried" })).toBeFocused();
    const section = page.getByRole("region", { name: "Not carried" });
    await expect(section.getByText("OddVex does not carry markets for part of a game", { exact: false })).toBeVisible();
    await expect(section.getByRole("link")).toHaveCount(0);
    await expect(page).toHaveURL(/\/app\/search$/);
  });

  test("a full name and a market opens the market's page", async ({ page }) => {
    await page.goto("/app/search");
    await page.getByLabel("Search markets").fill("Evander Tidewell boards");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page).toHaveURL(/\/app\/props\/plr_nba_hct_1\?market=rebounds$/);
  });

  test("the search page has no detectable WCAG A/AA violations, with and without an answer", async ({ page }) => {
    await page.goto("/app/search");
    await bodyShown(page);
    const scan = async () => {
      const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      return results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes[0]?.target.join(" ")}`);
    };
    expect(await scan()).toEqual([]);
    await page.getByLabel("Search markets").fill("tidewell points");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: "Choose one" })).toBeVisible();
    expect(await scan()).toEqual([]);
  });
});

test.describe("market search with the flag off", () => {
  test("the navigation has no Search entry and the page is not found", async ({ page }) => {
    await page.goto("/app/games");
    await bodyShown(page);
    await openMoreOnPhone(page);
    await expect(page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Search", exact: true })).toHaveCount(0);
    expect((await page.goto("/app/search"))?.status()).toBe(404);
  });
});

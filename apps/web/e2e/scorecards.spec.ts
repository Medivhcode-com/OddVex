import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "./fixtures";
import { API, bodyShown, openMoreOnPhone, setFlag, sidewaysOverflow } from "./helpers";

/**
 * Open scorecards (F12). The end-to-end database holds one synthetic series of 64 records over
 * 34 games (`services/api/tests/e2e_seed_scorecards.py`). The `open_scorecards` flag starts off;
 * each test that needs it on turns it on and always turns it off again.
 */

/** The union of the value screen's banned wording and the marketing spec's phrases. */
const BANNED = [
  /guarantee/i,
  /free money/i,
  /\blocks?\b/i,
  /risk[- ]free/i,
  /\+\s?ev pick/i,
  /best bets?\b/i,
  /sure thing/i,
  /can[’']t lose/i,
  /top picks?/i,
  /win either way/i,
];
const CELEBRATORY = [/congrat/i, /hot streak/i, /on fire/i, /heater/i, /crush/i, /well done/i, /nice work/i, /!/];

async function audit(page: Page) {
  await page.evaluate(async () => {
    await Promise.all(
      document.getAnimations().map((animation) => {
        const timing = animation.effect?.getComputedTiming();
        return timing && timing.iterations === Infinity ? null : animation.finished.catch(() => null);
      }),
    );
  });
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length} node(s), e.g. ${v.nodes[0]?.target.join(" ")}`);
}

/**
 * The words of the page as a reader or a screen reader gets them: every text node of `main`
 * outside an `aria-hidden` decoration (the notice's "!" mark is a glyph, not wording).
 */
async function checkWording(page: Page) {
  const text = await page.locator("main").evaluate((main) => {
    const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    const words: string[] = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.parentElement?.closest('[aria-hidden="true"]')) words.push(node.textContent ?? "");
    }
    return words.join(" ");
  });
  expect(text).toContain("Preview data");
  for (const banned of [...BANNED, ...CELEBRATORY]) expect(text, String(banned)).not.toMatch(banned);
}

test.describe("open scorecards", () => {
  test("with the flag off both pages are not found and nothing links to them", async ({ page, request }) => {
    await setFlag(request, "open_scorecards", false);
    expect((await page.goto("/app/scorecards"))?.status()).toBe(404);
    expect((await page.goto("/app/scorecards/value_flags"))?.status()).toBe(404);
    expect((await request.get(`${API}/v1/scorecards`)).status()).toBe(404);
    await page.goto("/app/value");
    await bodyShown(page);
    await expect(page.getByRole("link", { name: "How past value flags compared with the closing line" })).toHaveCount(0);
    await openMoreOnPhone(page);
    await expect(page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Scorecards", exact: true })).toHaveCount(0);
  });

  test.describe("with the flag on", () => {
    test.beforeEach(async ({ request }) => {
      await setFlag(request, "open_scorecards", true);
    });
    test.afterEach(async ({ request }) => {
      await setFlag(request, "open_scorecards", false);
    });

    test("the index and the series render the seeded series, linked from the value page and the navigation", async ({ page, request }) => {
      const index = await (await request.get(`${API}/v1/scorecards`)).json();
      const [series] = index.signals[0].series;
      expect(series.records).toBe(64);

      await page.goto("/app/value");
      await page.getByRole("link", { name: "How past value flags compared with the closing line" }).click();
      await expect(page).toHaveURL(/\/app\/scorecards$/);
      await expect(page.getByRole("heading", { level: 1, name: "Scorecards" })).toBeVisible();
      await expect(page.getByText("64 records in 34 games", { exact: false })).toBeVisible();
      await openMoreOnPhone(page);
      await expect(page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Scorecards", exact: true }).filter({ visible: true })).toHaveAttribute("aria-current", "page");
      await checkWording(page);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);

      await page.getByRole("link", { name: `Series ${series.id} (current)` }).click();
      await expect(page).toHaveURL(new RegExp(`/app/scorecards/value_flags\\?series=${series.id}$`));
      await expect(page.getByRole("heading", { level: 1, name: "Value flags" })).toBeVisible();
      const detail = await (await request.get(`${API}/v1/scorecards/value_flags/series/${series.id}`)).json();
      const close = page.getByRole("region", { name: "Compared with the closing line" });
      await expect(close.getByText(/n = \d+ in \d+ games; 95% interval/).first()).toBeVisible();
      await expect(close.getByText(`${detail.summary.records} records in ${detail.summary.games} games`)).toBeVisible();
      await expect(page.getByRole("table", { name: /Calibration/ })).toBeVisible();
      await expect(page.getByRole("region", { name: "Edge as estimated at the flag" }).getByText("not a measured return", { exact: false })).toBeVisible();
      await expect(page.getByRole("table", { name: /considered/ })).toBeVisible();
      for (const limit of detail.limits) await expect(page.getByText(limit)).toBeVisible();
      const records = page.getByRole("table", { name: /Value flag records/ });
      await expect(records.locator("tbody tr")).toHaveCount(50);
      // Records stay public for years: every time carries its year.
      await expect(records.locator("tbody tr").first().locator("td").first()).toHaveText(/\b20\d\d,/);
      await expect(page.getByText(/Started [A-Z][a-z]{2} \d{1,2}, 20\d\d,/)).toBeVisible();
      await checkWording(page);
      expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);

      // The older records are reached by the link, and the second page holds the rest.
      await page.getByRole("link", { name: "Show older records" }).click();
      await expect(page).toHaveURL(/before=\d+/);
      await expect(records.locator("tbody tr")).toHaveCount(14);
      await expect(page.getByRole("link", { name: "Show older records" })).toHaveCount(0);
    });

    test("the records table and the older-records link are reached by keyboard @desktop-only", async ({ page }) => {
      await page.goto("/app/scorecards/value_flags");
      const older = page.getByRole("link", { name: "Show older records" });
      await expect(older).toBeVisible();
      let reached = false;
      for (let presses = 0; presses < 200 && !reached; presses += 1) {
        await page.keyboard.press("Tab");
        reached = await older.evaluate((element) => element === document.activeElement);
      }
      expect(reached, "Show older records is reachable with Tab").toBe(true);
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/before=\d+/);
    });

    for (const theme of ["dark", "light"] as const) {
      test(`both pages have no detectable WCAG A/AA violations, ${theme} theme`, async ({ page }) => {
        await page.addInitScript((value) => {
          try {
            localStorage.setItem("ov-theme", value);
            localStorage.setItem("ov-autorefresh", "off");
          } catch {}
        }, theme);
        for (const path of ["/app/scorecards", "/app/scorecards/value_flags"]) {
          await page.goto(path);
          await bodyShown(page);
          await expect(page.locator("h1")).toHaveCount(1);
          expect(await audit(page), path).toEqual([]);
        }
      });
    }
  });
});

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "./fixtures";
import { bodyShown, setFlag, sidewaysOverflow, signUp } from "./helpers";

/**
 * Leak Report (F03): the page is not found and the tracker has no link while either flag is
 * off; with both on, a new account's week shows the three cost panels, the week links and an
 * accessible page. The figures themselves are checked by the API tests.
 */
test.describe("leak report", () => {
  test.afterEach(async ({ request }) => {
    await setFlag(request, "leak_report", false);
    await setFlag(request, "snapshot_archive", false);
  });

  test("is not found, and not linked, while a flag is off", async ({ page, request }) => {
    await signUp(page, "leakoff");
    expect((await page.goto("/app/tracker/leak"))?.status()).toBe(404);
    await setFlag(request, "leak_report", true);
    expect((await page.goto("/app/tracker/leak"))?.status()).toBe(404);
    await page.goto("/app/tracker");
    await bodyShown(page);
    await expect(page.getByRole("link", { name: "Leak Report" })).toHaveCount(0);
  });

  test("shows the week's cost panels with both flags on", async ({ page, request }) => {
    await setFlag(request, "leak_report", true);
    await setFlag(request, "snapshot_archive", true);
    await signUp(page, "leakon");
    await page.goto("/app/tracker");
    await page.getByRole("link", { name: "Leak Report" }).click();
    await expect(page.getByRole("heading", { level: 1, name: /^Leak Report, \d{4}-W\d{2}$/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Paid above the best price at your books" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Your prices against the best close at your books" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Net result" })).toBeVisible();
    const previous = page.getByRole("navigation", { name: "Weeks" }).getByRole("link", { name: /^Previous week/ });
    await expect(previous).toBeVisible();
    await previous.focus();
    await expect(previous).toBeFocused();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);
  });
});

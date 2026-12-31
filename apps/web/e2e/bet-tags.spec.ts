import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext } from "@playwright/test";
import { expect, test } from "./fixtures";
import { API, bodyShown, PASSWORD, setFlag, sidewaysOverflow, signUp } from "./helpers";

/**
 * Bet tags (F15), end to end: make a tag on the tags page, tag a bet from the tracker by
 * keyboard, filter by it, see results by tag, export the CSV and import it into a second
 * account. Bets are written through the API as the signed-up user; fictional books and teams.
 */
async function seed(request: APIRequestContext, email: string) {
  const login = await request.post(`${API}/v1/auth/login`, { data: { email, password: PASSWORD } });
  const headers = { authorization: `Bearer ${(await login.json()).access_token}` };
  for (const [selection, notes] of [
    ["Harbor City Tides ML", "Model edge, \"strong\"\nsecond line"],
    ["Ironvale Anvils ML", "=SUM(A1)"],
  ]) {
    const created = await request.post(`${API}/v1/bets`, {
      headers,
      data: { bet_type: "straight", stake: 10, sportsbook: "Northline (fictional)", notes, legs: [{ selection, market: "moneyline", odds: "+110" }] },
    });
    expect(created.status()).toBe(201);
    const settled = await request.post(`${API}/v1/bets/${(await created.json()).id}/settle`, { headers, data: { result: "won" } });
    expect(settled.ok()).toBe(true);
  }
}

test.describe("bet tags", () => {
  test.afterEach(async ({ request }) => {
    await setFlag(request, "bet_tags", false);
  });

  test("tag a bet, filter, see results, export and import", async ({ page, request }) => {
    await setFlag(request, "bet_tags", true);
    const email = await signUp(page, "tags");
    await seed(request, email);

    await page.goto("/app/tracker");
    await page.getByRole("link", { name: "Manage tags" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Bet tags" })).toBeVisible();
    await page.getByRole("button", { name: "Own model" }).click();
    await expect(page.getByLabel("New tag")).toHaveValue("Own model");
    await page.getByRole("button", { name: "Add tag" }).click();
    await expect(page.getByTestId("tag-row")).toContainText("Own model");
    await expect(page.getByRole("link", { name: "Analytics page" })).toBeVisible();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);

    // Tag the first bet from the tracker, by keyboard.
    await page.goto("/app/tracker");
    const button = page.getByRole("button", { name: "Tags for Harbor City Tides ML" });
    await button.focus();
    await page.keyboard.press("Enter");
    const box = page.getByRole("checkbox", { name: "Own model" });
    await box.focus();
    await page.keyboard.press("Space");
    await expect(box).toBeChecked();
    await page.getByRole("button", { name: "Save tags" }).click();
    await expect(page.getByText("Tags: Own model")).toBeVisible();

    // Results by tag, on the analytics page (its flag is on by default).
    await page.goto("/app/tracker/analytics");
    await expect(page.getByRole("heading", { name: "Results by tag" })).toBeVisible();
    await expect(page.getByTestId("tag-result-row")).toContainText("Not enough data (1 of 30 settled bets that count)");
    await page.goto("/app/tracker");

    // Filter by the tag.
    await page.getByLabel("Show bets tagged").selectOption({ label: "Own model" });
    await expect(page).toHaveURL(/\/app\/tracker\?tag=/);
    await expect(page.getByText("Harbor City Tides ML").first()).toBeVisible();
    await expect(page.getByText("Ironvale Anvils ML")).toHaveCount(0);

    // Export, then import into the same account (all already here) and into a second one.
    await page.goto("/app/tracker/tags");
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
    expect(download.suggestedFilename()).toMatch(/^oddvex-bets-\d{4}-\d{2}-\d{2}\.csv$/);
    const file = await download.path();
    const text = readFileSync(file, "utf8");
    expect(text.startsWith("﻿bet_id,placed_at,")).toBe(true);
    expect(text).toContain("'=SUM(A1)");
    expect(text).toContain(",Own model,");
    await page.getByLabel("Import CSV").setInputFiles(file);
    await expect(page.getByTestId("csv-status")).toHaveText("Imported 0 bets, skipped 2 already here");

    await page.context().clearCookies();
    await signUp(page, "tags-second");
    await page.goto("/app/tracker/tags");
    await page.waitForLoadState("networkidle"); // the file input's handler is attached on hydration
    await page.getByLabel("Import CSV").setInputFiles(file);
    await expect(page.getByTestId("csv-status")).toHaveText("Imported 2 bets");
    await expect(page.getByTestId("tag-row")).toContainText("Own model");
    await expect(page.getByTestId("tag-row")).toContainText("1 bet");
  });

  test("is not found and not linked while its flag is off", async ({ page }) => {
    const response = await page.goto("/app/tracker/tags");
    expect(response?.status()).toBe(404);
    await signUp(page, "tags-off");
    // toHaveCount(0) passes on a tracker body that has not streamed in yet: read it once it is shown.
    await bodyShown(page);
    await expect(page.getByRole("link", { name: "Manage tags" })).toHaveCount(0);
    await expect(page.getByLabel("Show bets tagged")).toHaveCount(0);
  });
});

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { API, setFlag, signUp } from "./helpers";

/**
 * F04 Today on the web. The "Done when" line "the empty state renders": a new account, with the
 * flag on, finds the plain sentence on /app, and the panel has no serious accessibility
 * violation. With the flag off /app is what it was before (the watchlist, no Today request).
 * The flag is switched back off in `finally`, because the suite runs on one worker and later
 * specs, the screenshot ones included, render /app.
 */
test.describe.configure({ mode: "serial" });

function todayRequests(page: Page): string[] {
  const seen: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.includes("/v1/me/today")) seen.push(request.url());
  });
  return seen;
}

async function serious(page: Page, selector: string): Promise<string[]> {
  const results = await new AxeBuilder({ page }).include(selector).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`);
}

test.describe("Today", () => {
  test("with the flag off, /app shows the watchlist and never asks for Today", async ({ page, request }) => {
    await setFlag(request, "today", false);
    const seen = todayRequests(page);
    await signUp(page, "today-off");
    await page.goto("/app");
    await expect(page.getByRole("heading", { name: "Your watchlist" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Today", exact: true })).toHaveCount(0);
    await expect(page.getByText("Today did not load")).toHaveCount(0);
    expect(seen).toEqual([]);
  });

  test("with the flag on, a new account sees the plain empty state", async ({ page, request }) => {
    await setFlag(request, "today", true);
    try {
      await signUp(page, "today-empty");
      await page.goto("/app");
      const panel = page.getByRole("region", { name: "Today", exact: true });
      await expect(panel).toBeVisible();
      await expect(panel.getByText("Nothing needs your attention right now.")).toBeVisible();
      await expect(page.getByRole("heading", { name: "Your watchlist" })).toHaveCount(0);
      // The preview has premium_gating off, so this account gets live refresh and its pause button.
      await expect(panel.getByRole("button", { name: /Refreshing every 60s|Auto-refresh off/ })).toHaveAttribute("aria-pressed", /true|false/);
      expect(await serious(page, "[aria-labelledby='today-heading']")).toEqual([]);
    } finally {
      await setFlag(request, "today", false);
    }
  });

  test("the last player opened comes back, and only for the account that opened it", async ({ page, request }) => {
    await setFlag(request, "today", true);
    try {
      const players = await (await request.get(`${API}/v1/props?league=nba`)).json();
      const player = players[0].player as { id: string; name: string };
      await signUp(page, "today-research");
      await page.goto(`/app/props/${player.id}`);
      await expect(page.getByRole("heading", { name: player.name, level: 1 })).toBeVisible();
      // The player page remembers itself only once it runs in the browser: RememberResearch writes
      // the ov_last_research cookie after hydration, and the heading shows before that. Leave the
      // page only when the cookie is there; a reader who leaves before then is not remembered.
      await expect
        .poll(async () => (await page.context().cookies()).some((cookie) => cookie.name === "ov_last_research"))
        .toBe(true);
      await page.goto("/app");
      const panel = page.getByRole("region", { name: "Today", exact: true });
      const card = panel.getByRole("article", { name: "Pick up where you left off" });
      await expect(card).toBeVisible();
      await expect(card.getByText(player.name)).toBeVisible();
      await card.getByRole("link", { name: "Pick up where you left off" }).focus();
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(new RegExp(`/app/props/${player.id}$`));
      // Another account on the same browser, after the first one signs out: no card.
      await page.getByRole("button", { name: "Log out", exact: true }).click();
      await signUp(page, "today-other");
      await page.goto("/app");
      await expect(page.getByRole("region", { name: "Today", exact: true }).getByText("Nothing needs your attention right now.")).toBeVisible();
      await expect(page.getByRole("article", { name: "Pick up where you left off" })).toHaveCount(0);
    } finally {
      await setFlag(request, "today", false);
    }
  });
});

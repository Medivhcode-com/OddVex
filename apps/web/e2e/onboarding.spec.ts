import AxeBuilder from "@axe-core/playwright";
import type { Request } from "@playwright/test";
import { expect, test, type Page } from "./fixtures";
import { bodyShown, PASSWORD, setFlag, signUp } from "./helpers";

/**
 * F14 Import-First Setup on the web. "Done when": a new user reaches a populated Today screen in one flow and nothing
 * is saved without confirmation. The e2e API runs on the wall clock, so specific Today cards cannot be asserted here;
 * the populated Today is proven at the API (`test_onboarding_done_when.py`). This spec proves the flow: sign-up lands
 * on the welcome page, the import and the review send no write of their own, Save stores exactly what is ticked, and
 * the browser ends on /app with Today rendered from a request made after the confirm. Flags go back off in `finally`
 * because the suite runs on one worker.
 */
test.describe.configure({ mode: "serial" });

const FLAGS = ["onboarding", "profile_settings", "today"] as const;

/** Writes the page sends through the bridge, other than sign-up's own and the two sync calls. */
function writes(page: Page): string[] {
  const seen: string[] = [];
  page.on("request", (request: Request) => {
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/ov/") || request.method() === "GET") return;
    if (url.pathname.startsWith("/api/ov/v1/sync/connections")) return;
    seen.push(`${request.method()} ${url.pathname}`);
  });
  return seen;
}

async function signUpWithNext(page: Page, tag: string, next: string) {
  const email = `e2e-${tag}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@oddvex.test`;
  await page.goto(`/signup?next=${encodeURIComponent(next)}`);
  await page.getByLabel("Name").fill("Casey Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Create account" }).click();
  return email;
}

test.describe("Import-First Setup", () => {
  test("with the flag off, sign-up goes where it went before and the page is not found", async ({ page, request }) => {
    await setFlag(request, "onboarding", false);
    await signUp(page, "welcome-off");
    const answer = await page.goto("/app/welcome");
    expect(answer?.status()).toBe(404);
    await page.goto("/app/settings");
    await bodyShown(page);
    await expect(page.getByRole("link", { name: "Set up from your bets" })).toHaveCount(0);
  });

  test("a new user connects, reviews, saves what is ticked and lands on Today", async ({ page, request }) => {
    for (const flag of FLAGS) await setFlag(request, flag, true);
    try {
      const sent = writes(page);
      await signUpWithNext(page, "welcome", "/app/tracker");
      await expect(page).toHaveURL(/\/app\/welcome\?next=%2Fapp%2Ftracker$/);
      await expect(page.getByRole("heading", { name: "Set up OddVex from your bets", level: 1 })).toBeVisible();
      expect(sent).toEqual([]);

      await page.getByRole("button", { name: /Connect and import/ }).click();
      const review = page.getByRole("heading", { name: "Review the suggestions" });
      await expect(review).toBeVisible();
      await expect(review).toBeFocused();
      // The import and the proposal: the only POST so far is the proposal, which writes nothing.
      expect(sent).toEqual(["POST /api/ov/v1/me/onboarding/proposal"]);
      const profile = await (await page.request.get("/api/ov/v1/me/profile")).json();
      expect(profile.version).toBe(0);
      expect((await (await page.request.get("/api/ov/v1/watchlist")).json()).items).toEqual([]);

      const teams = page.getByRole("group", { name: "Teams to follow" }).getByRole("checkbox");
      expect(await teams.count()).toBeGreaterThanOrEqual(2);
      const names = await page.getByRole("group", { name: "Teams to follow" }).locator("label").allInnerTexts();
      const unticked = names[0].replace(/\s*\(.*\)\s*$/, "");
      await teams.first().uncheck();
      await page.getByLabel("Your state").selectOption("NJ");

      const results = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      expect(results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);

      // The order of events: the confirm answer, then the request for /app, whose server render reads Today.
      const order: string[] = [];
      page.on("response", (r) => {
        if (new URL(r.url()).pathname === "/api/ov/v1/me/onboarding/confirm") order.push("confirm");
      });
      page.on("request", (r) => {
        if (new URL(r.url()).pathname === "/app") order.push("app");
      });
      const confirmed = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/ov/v1/me/onboarding/confirm");
      await page.getByRole("button", { name: "Save and go to Today" }).click();
      const answer = await confirmed;
      expect(answer.status()).toBe(200);
      const body = answer.request().postDataJSON();
      expect(body.profile).toEqual({ state: "NJ", unit_size: expect.any(Number) });
      expect(body.watchlist).toHaveLength(names.length - 1);
      await expect(page).toHaveURL(/\/app$/);
      expect(order.indexOf("app")).toBeGreaterThan(order.indexOf("confirm"));
      await expect(page.getByRole("region", { name: "Today", exact: true })).toBeVisible();
      expect(sent).toEqual(["POST /api/ov/v1/me/onboarding/proposal", "POST /api/ov/v1/me/onboarding/confirm"]);

      const watched = ((await (await page.request.get("/api/ov/v1/watchlist")).json()).items as { label: string }[]).map((item) => item.label);
      expect(watched.length).toBe(names.length - 1);
      expect(watched).not.toContain(unticked);
      await page.goto("/app/settings");
      await expect(page.getByLabel("State", { exact: true })).toHaveValue("NJ");
      await expect(page.getByRole("link", { name: "Set up from your bets" })).toBeVisible();
    } finally {
      for (const flag of FLAGS) await setFlag(request, flag, false);
    }
  });

  test("Skip saves nothing and goes on to next", async ({ page, request }) => {
    for (const flag of FLAGS) await setFlag(request, flag, true);
    try {
      const sent = writes(page);
      await signUpWithNext(page, "welcome-skip", "/app/tracker");
      await expect(page).toHaveURL(/\/app\/welcome\?next=%2Fapp%2Ftracker$/);
      await page.getByRole("link", { name: "Skip for now" }).click();
      await expect(page).toHaveURL(/^[^?]*\/app\/tracker$/);
      expect(sent).toEqual([]);
      expect((await (await page.request.get("/api/ov/v1/me/profile")).json()).version).toBe(0);
    } finally {
      for (const flag of FLAGS) await setFlag(request, flag, false);
    }
  });
});

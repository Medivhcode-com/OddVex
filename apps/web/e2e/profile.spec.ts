import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext, Request } from "@playwright/test";
import { expect, test, type Page } from "./fixtures";
import { API, bodyShown, openMoreOnPhone, PASSWORD, setFlag, sidewaysOverflow, signUp } from "./helpers";

/**
 * P0.4, the "Done when" line on the web: a change on one client appears on the other. The browser is one client; a
 * second session of the same account, signed in through the API, is the other. Synthetic accounts only.
 */
test.describe.configure({ mode: "serial" });

async function secondSession(request: APIRequestContext, email: string) {
  const response = await request.post(`${API}/v1/auth/login`, { data: { email, password: PASSWORD } });
  expect(response.ok(), "second session signs in").toBe(true);
  const headers = { authorization: `Bearer ${(await response.json()).access_token}` };
  return {
    patch: async (body: Record<string, unknown>) => {
      const answer = await request.patch(`${API}/v1/me/profile`, { data: body, headers });
      expect(answer.ok(), `PATCH ${JSON.stringify(body)}`).toBe(true);
      return answer.json();
    },
    get: async () => (await request.get(`${API}/v1/me/profile`, { headers })).json(),
  };
}

const isProfileCall = (r: Request) => new URL(r.url()).pathname.startsWith("/api/ov/v1/me/profile");
const tabComesBack = (page: Page) => page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));

async function firstGamePrice(page: Page, request: APIRequestContext) {
  const events = await (await request.get(`${API}/v1/events?status=upcoming`)).json();
  await page.goto(`/app/games/${events[0].id}`);
  return page.getByRole("table", { name: /prices by sportsbook/i }).locator("tbody .num.font-medium").first();
}

test.describe("profile settings", () => {
  test.beforeAll(async ({ request }) => setFlag(request, "profile_settings", true));
  test.afterAll(async ({ request }) => setFlag(request, "profile_settings", false));

  test("a change on one client appears on the other", async ({ page, request }) => {
    const email = await signUp(page, "profile-sync");
    const other = await secondSession(request, email);
    const price = await firstGamePrice(page, request);
    await expect(price).toHaveText(/^[+−]\d+$/);

    // The other client changes the format. The tab comes back into view: no reload, no navigation.
    await other.patch({ odds_format: "decimal" });
    const url = page.url();
    await tabComesBack(page);
    await expect(price).toHaveText(/^\d+\.\d{2}$/);
    await other.patch({ odds_format: "implied_probability" });
    await tabComesBack(page);
    await expect(price).toHaveText(/^\d+\.\d%$/);
    expect(page.url()).toBe(url);

    // A state set on the other client is what Settings shows on its next read.
    await other.patch({ state: "NJ" });
    await page.goto("/app/settings");
    await expect(page.getByLabel("State", { exact: true })).toHaveValue("NJ");

    // And the other way: a change made here is what the other client reads. Save sends only what changed.
    await page.getByLabel("State", { exact: true }).selectOption("PA");
    const sent = page.waitForRequest((r) => isProfileCall(r) && r.method() === "PATCH");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    expect((await sent).postDataJSON()).toEqual({ state: "PA" });
    await expect(page.getByRole("status").filter({ hasText: "Saved." })).toBeVisible();
    expect((await other.get()).state).toBe("PA");

    const toggle = page.getByRole("group", { name: "Odds format" }).first();
    await toggle.getByRole("button", { name: "Decimal" }).click();
    await expect(toggle.getByRole("button", { name: "Decimal" })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(async () => (await other.get()).odds_format).toBe("decimal");
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("a form left open does not put back what another device changed", async ({ page, request }) => {
    const email = await signUp(page, "profile-stale");
    const other = await secondSession(request, email);
    await page.goto("/app/settings");
    await expect(page.getByLabel("State", { exact: true })).toHaveValue("unknown");

    // The phone sets a state and two books while this form is open and shows none.
    await other.patch({ state: "NJ", books_held: ["northline", "summit"] });
    await page.getByLabel("Unit size ($)").fill("25");
    const answered = page.waitForResponse((r) => isProfileCall(r.request()) && r.request().method() === "PATCH");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    const response = await answered;
    expect(response.request().postDataJSON()).toEqual({ unit_size: 25 });
    // Read the other session only once the server has answered this one's write.
    expect(response.status()).toBe(200);
    const after = await other.get();
    expect([after.state, after.books_held, after.unit_size]).toEqual(["NJ", ["northline", "summit"], 25]);
  });

  test("saving another setting keeps the browser's odds format while the account has chosen none", async ({ page, request }) => {
    const email = await signUp(page, "profile-device-format");
    const other = await secondSession(request, email);
    // This browser chose Decimal (the cookie the toggle writes); the account has no format.
    await page.context().addCookies([{ name: "ov_odds", value: "decimal", url: new URL(page.url()).origin }]);
    await page.goto("/app/settings");
    const toggle = page.getByRole("group", { name: "Odds format" }).first();
    await expect(toggle.getByRole("button", { name: "Decimal" })).toHaveAttribute("aria-pressed", "true");

    // Only the state is saved. The account's row is created without a format, so nothing replaces Decimal.
    await page.getByLabel("State", { exact: true }).selectOption("PA");
    const sent = page.waitForRequest((r) => isProfileCall(r) && r.method() === "PATCH");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    expect((await sent).postDataJSON()).toEqual({ state: "PA" });
    await expect(page.getByRole("status").filter({ hasText: "Saved." })).toBeVisible();
    const stored = await other.get();
    expect([stored.version, stored.state, stored.odds_format]).toEqual([1, "PA", null]);
    await expect(toggle.getByRole("button", { name: "Decimal" })).toHaveAttribute("aria-pressed", "true");
    // The tab comes back and reads the row: still Decimal, and the cookie is not overwritten.
    await tabComesBack(page);
    await expect.poll(async () => (await page.context().cookies()).find((c) => c.name === "ov_odds")?.value).toBe("decimal");
    await page.reload();
    await expect(page.getByRole("group", { name: "Odds format" }).first().getByRole("button", { name: "Decimal" })).toHaveAttribute("aria-pressed", "true");
  });

  test("opening Settings by an in-app link reads the profile", async ({ page, request }) => {
    const email = await signUp(page, "profile-nav");
    const other = await secondSession(request, email);
    // A marker on the window: it survives an in-app navigation and is lost on a full load.
    await page.evaluate(() => Object.assign(window, { __sameDocument: true }));
    await other.patch({ state: "NJ" });
    await openMoreOnPhone(page);
    await page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Settings", exact: true }).filter({ visible: true }).first().click();
    await expect(page).toHaveURL(/\/app\/settings$/);
    await expect(page.getByLabel("State", { exact: true })).toHaveValue("NJ");
    expect(await page.evaluate(() => (window as unknown as { __sameDocument?: boolean }).__sameDocument)).toBe(true);
  });

  test("settings with profile settings on have no detectable WCAG A/AA violations", async ({ page }) => {
    await signUp(page, "profile-a11y");
    await page.goto("/app/settings");
    await expect(page.getByRole("heading", { name: "Profile" })).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
  });

  test("while the flag is off the browser never asks for the profile and only two formats are offered", async ({ page, request }) => {
    await signUp(page, "profile-off");
    await setFlag(request, "profile_settings", false);
    try {
      const calls: string[] = [];
      page.on("request", (r) => {
        if (isProfileCall(r)) calls.push(r.url());
      });
      const price = await firstGamePrice(page, request);
      await expect(price).toHaveText(/^[+−]\d+$/);
      await tabComesBack(page);
      await page.goto("/app/settings");
      await bodyShown(page);
      await expect(page.getByRole("heading", { name: "Profile" })).toHaveCount(0);
      const toggle = page.getByRole("group", { name: "Odds format" }).first();
      // The text the toggle had before P0.4 (shown capitalised), so its accessible names are unchanged too.
      await expect(toggle.getByRole("button")).toHaveText(["american", "decimal"]);
      await tabComesBack(page);
      expect(calls).toEqual([]);
    } finally {
      await setFlag(request, "profile_settings", true);
    }
  });
});

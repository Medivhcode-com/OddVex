import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "./fixtures";
import { API, setFlag, signUp } from "./helpers";

/**
 * F01 Check My Bet on the web: hidden while its flag is off; with it on, a slip typed with the keyboard is checked,
 * every leg is either priced or says why it cannot be, the page passes axe, and "Log to tracker" logs the bet.
 * Synthetic teams and sportsbook only; the e2e API runs the synthetic provider.
 */
test.describe.configure({ mode: "serial" });

const SLIP = "Parlay (2 legs)\nSunhaven Skylarks ML -119 (vs Marrow Point Beacons)\nStonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\nStake $10\nBook: Northline";

test.describe("check my bet", () => {
  test.afterAll(async ({ request }) => setFlag(request, "check_my_bet", false));

  test("is not there while its flag is off", async ({ page, request }) => {
    await setFlag(request, "check_my_bet", false);
    await signUp(page, "check-off");
    const response = await page.goto("/app/check");
    expect(response?.status()).toBe(404);
    await page.goto("/app/tracker");
    await expect(page.getByRole("link", { name: "Check my bet" })).toHaveCount(0);
    const api = await request.post(`${API}/v1/check-my-bet`, { data: { text: SLIP } });
    expect(api.status()).toBe(404);
  });

  test("checks a typed slip, passes axe and logs the bet", async ({ page, request }) => {
    await setFlag(request, "check_my_bet", true);
    await signUp(page, "check-on");
    await page.goto("/app/check");
    await expect(page.getByRole("heading", { name: "Check my bet", level: 1 })).toBeVisible();

    // The keyboard alone: focus the slip, type it, tab to the button and press Enter.
    const slip = page.getByLabel("Slip", { exact: true });
    await slip.focus();
    await page.keyboard.insertText(SLIP);
    await expect(slip).toHaveValue(SLIP);
    const check = page.getByRole("button", { name: "Check slip" });
    await check.focus();
    await page.keyboard.press("Enter");

    const legs = page.getByRole("list", { name: "Legs" }).getByRole("listitem");
    await expect(legs).toHaveCount(2);
    for (const leg of await legs.all()) {
      // Each leg says in words whether it is priced; a leg that is not shows a reason.
      await expect(leg.getByText(/^(Priced|Cannot price)$/)).toBeVisible();
    }
    await expect(page.getByText(/^2 legs: \d priced, \d cannot be priced\.$/)).toBeVisible();
    // Hard rule 2: a combined fair price, when there is one, states its sample size and its time.
    const combined = page.getByRole("region", { name: "Combined" });
    if ((await combined.getByText("Fair price", { exact: true }).count()) > 0) {
      await expect(combined.getByText(/^From 2 legs, each the mean of at least \d+ sportsbooks?, as of \S/)).toBeVisible();
    }
    // The header is shown as a line not read as a leg, so the user can see nothing was left out.
    const ignored = page.getByRole("region", { name: "Lines not read as legs" });
    await expect(ignored.getByRole("listitem")).toHaveText(["Parlay (2 legs)"]);
    await expect(page.getByText(/consensus estimate from sportsbook prices, not a prediction/)).toBeVisible();

    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);

    await page.getByRole("button", { name: "Log to tracker" }).click();
    await expect(page.getByText("The bet is in your tracker.")).toBeVisible();
    await page.goto("/app/tracker");
    // The logged bet is the slip's: two legs, the sportsbook as written.
    await expect(page.getByText(/^2-leg (same-game )?parlay$/).first()).toBeVisible();
    await expect(page.getByText(/Northline/).first()).toBeVisible();
  });
});

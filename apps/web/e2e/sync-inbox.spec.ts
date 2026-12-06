import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext } from "@playwright/test";
import { expect, test } from "./fixtures";
import { API, PASSWORD, setFlag, sidewaysOverflow, signUp } from "./helpers";

type Bet = { id: string; external_bet_id: string | null; placed_at: string };

/**
 * Sync inbox (F02), end to end on the mock sync provider. Setup goes through the API as the
 * signed-up user: connect, import twice, enter a copy of an imported bet by hand, and grade an
 * imported bet differently from the source. The inbox is then used through the page only.
 */
async function seed(request: APIRequestContext, email: string) {
  const login = await request.post(`${API}/v1/auth/login`, { data: { email, password: PASSWORD } });
  const headers = { authorization: `Bearer ${(await login.json()).access_token}` };
  const connection = await (await request.post(`${API}/v1/sync/connections`, { data: { provider: "mock" }, headers })).json();
  for (let i = 0; i < 2; i++) expect((await request.post(`${API}/v1/sync/connections/${connection.id}/sync`, { headers })).ok()).toBe(true);
  const bets = (await (await request.get(`${API}/v1/bets`, { headers })).json()) as Bet[];
  const first = bets.find((bet) => bet.external_bet_id === "mock-0001");
  const second = bets.find((bet) => bet.external_bet_id === "mock-0002");
  expect(first && second).toBeTruthy();
  const copy = await request.post(`${API}/v1/bets`, {
    headers,
    data: {
      bet_type: "straight",
      stake: 25,
      sportsbook: "Mockingbird Sportsbook (mock)",
      placed_at: new Date(new Date(first!.placed_at).getTime() + 60 * 60 * 1000).toISOString(),
      legs: [{ selection: "Tides ML", market: "moneyline", odds: -135 }],
    },
  });
  expect(copy.status()).toBe(201);
  expect((await request.post(`${API}/v1/bets/${second!.id}/settle`, { headers, data: { result: "won" } })).ok()).toBe(true);
}

test.describe("sync inbox", () => {
  test.afterEach(async ({ request }) => {
    await setFlag(request, "sync_inbox", false);
  });

  test("shows each side, corrects with confirmation and undoes", async ({ page, request }) => {
    await setFlag(request, "sync_inbox", true);
    const email = await signUp(page, "inbox");
    await seed(request, email);

    await page.goto("/app/tracker");
    await page.getByRole("link", { name: "Sync inbox" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Sync inbox" })).toBeVisible();
    await expect(page.getByText("Every import from this account recorded its dates.")).toBeVisible();
    // The account's sentence is the API's: it counts as compared only bets the source has settled.
    await expect(page.getByText(/imported bets from this account, \d+ compared with what the source sent\./)).toBeVisible();

    const grading = page.getByTestId("inbox-grading");
    const duplicate = page.getByTestId("inbox-duplicate");
    await expect(grading).toHaveCount(1);
    await expect(duplicate).toHaveCount(1);
    await expect(grading.getByText("The source recorded this bet as lost, payout $0.00.")).toBeVisible();
    await expect(grading.getByRole("heading", { name: "Source recorded" })).toBeVisible();
    await expect(grading.getByRole("heading", { name: "Your OddVex record" })).toBeVisible();
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(axe.violations.map((v) => v.id)).toEqual([]);

    // Opening a confirmation moves focus to Confirm; Cancel returns it to the button that opened it.
    await grading.getByRole("button", { name: /^Correct my record/ }).click();
    await expect(grading.getByRole("button", { name: "Confirm" })).toBeFocused();
    await grading.getByRole("button", { name: "Cancel" }).click();
    await expect(grading.getByRole("button", { name: /^Correct my record/ })).toBeFocused();

    // Correct the grading disagreement: nothing happens until it is confirmed.
    await grading.getByRole("button", { name: /^Correct my record/ }).click();
    await expect(grading.getByText("Record this bet as the source did: lost, payout $0.00. You can undo this.")).toBeVisible();
    await grading.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByTestId("inbox-status")).toHaveText("Recorded as the source did. You can undo it in History.");
    await expect(page.getByTestId("inbox-grading")).toHaveCount(0);
    const history = page.getByTestId("inbox-history-item");
    await expect(history.first()).toContainText("Recorded as the source did: Grading disagreement");

    // Undo it: the disagreement is back.
    await history.first().getByRole("button", { name: /^Undo:/ }).click();
    await history.first().getByRole("button", { name: "Undo", exact: true }).click();
    await expect(page.getByTestId("inbox-grading")).toHaveCount(1);
    await expect(history.first()).toContainText("Undone");

    // Remove the hand-entered copy. The card says what was compared, not that it is one bet.
    await expect(duplicate.getByText(/^These look like the same bet: /)).toBeVisible();
    await duplicate.getByRole("button", { name: /^Correct my record/ }).click();
    await duplicate.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByTestId("inbox-status")).toHaveText("Removed the bet entered by hand. You can undo it in History.");
    await expect(page.getByTestId("inbox-duplicate")).toHaveCount(0);
  });

  test("is not found while its flag is off", async ({ page }) => {
    const response = await page.goto("/app/tracker/inbox");
    expect(response?.status()).toBe(404);
  });
});

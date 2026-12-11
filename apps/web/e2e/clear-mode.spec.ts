import AxeBuilder from "@axe-core/playwright";
import type { APIRequestContext, Locator } from "@playwright/test";
import { expect, test, type Page } from "./fixtures";
import { API, bodyShown, logIn, PASSWORD, setFlag, signUp } from "./helpers";

/**
 * F08 Clear Mode on the web.
 *
 * Line A: the odds, value and tracker screens pass automated WCAG 2.2 AA checks with zero serious violations.
 * Line B: live announcements occur at most once per 10 seconds per focused row (the throttle's edge cases are in
 * src/lib/announcer.test.ts; this proves the shipped wiring with Playwright's controlled clock).
 * Synthetic accounts and the e2e API's synthetic board only.
 */
test.describe.configure({ mode: "serial" });

const DEMO = { email: "demo@oddvex.test", password: "oddvex-demo-2026" };

/**
 * The screens the Clear Mode audit visits. Add a screen here, and only here. `{game}` is the first upcoming game.
 * The first eight are the "Done when" screens (odds, value, tracker); Settings is where the switch is.
 */
const SCREENS = [
  "/app/odds",
  "/app/odds?market=spread",
  "/app/games/{game}",
  "/app/games/{game}?market=total",
  "/app/value",
  "/app/value?league=nba&market=spread&min_edge=0.05",
  "/app/tracker",
  "/app/tracker/analytics",
  "/app/settings",
];

/**
 * Flags of other backlog items that add elements to these screens. The audit runs once more with each set switched on.
 * Add a set here, and only here, when such an item is merged (for example F06 `dollar_view`, F07 `tap_to_explain`).
 */
const EXTRA_FLAG_RUNS: { name: string; flags: string[]; profile?: Record<string, unknown> }[] = [];

async function apiSession(request: APIRequestContext, email: string, password = PASSWORD) {
  const response = await request.post(`${API}/v1/auth/login`, { data: { email, password } });
  expect(response.ok(), `${email} signs in through the API`).toBe(true);
  const headers = { authorization: `Bearer ${(await response.json()).access_token}` };
  return {
    patch: async (body: Record<string, unknown>) => {
      const answer = await request.patch(`${API}/v1/me/profile`, { data: body, headers });
      expect(answer.ok(), `PATCH ${JSON.stringify(body)}: ${answer.status()}`).toBe(true);
      return answer.json();
    },
  };
}

async function firstGame(request: APIRequestContext): Promise<string> {
  const events = await (await request.get(`${API}/v1/events?status=upcoming`)).json();
  return events[0].id as string;
}

/** Waits until animations have finished, as a11y.spec.ts does, so no half-faded colour is audited. */
async function settleAnimations(page: Page) {
  await page.evaluate(async () => {
    await Promise.all(
      document.getAnimations().map((animation) => {
        const timing = animation.effect?.getComputedTiming();
        return timing && timing.iterations === Infinity ? null : animation.finished.catch(() => null);
      }),
    );
  });
}

function described(violations: { id: string; impact?: string | null; nodes: { target: unknown[] }[] }[]) {
  return violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.length} node(s), e.g. ${v.nodes[0]?.target.join(" ")}`);
}

/**
 * The audit of one page in Clear Mode, once its body is on screen (axe skips the hidden, still streaming body): the
 * mode is applied, then the WCAG 2.2 A/AA rules, then enhanced contrast.
 */
async function auditClear(page: Page, path: string) {
  await bodyShown(page);
  await expect(page.locator("html"), `${path}: Clear Mode is applied`).toHaveAttribute("data-display", "clear");
  await expect(page.locator('div[data-display="clear"]'), path).toHaveCount(1);
  await settleAnimations(page);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(described(serious), `${path}: serious or critical WCAG 2.2 AA violations`).toEqual([]);
  expect(described(results.violations), `${path}: any WCAG 2.2 AA violation`).toEqual([]);
  const enhanced = await new AxeBuilder({ page }).withRules(["color-contrast-enhanced"]).analyze();
  expect(described(enhanced.violations), `${path}: 7:1 contrast (high contrast)`).toEqual([]);
}

async function switchClearOn(page: Page) {
  await page.goto("/app/settings");
  const toggle = page.getByRole("switch", { name: "Clear Mode" });
  if (!(await toggle.isChecked())) {
    const sent = page.waitForRequest((r) => new URL(r.url()).pathname.endsWith("/v1/me/profile") && r.method() === "PATCH");
    await toggle.check();
    expect((await sent).postDataJSON()).toEqual({ display_mode: "clear" });
  }
  await expect(page.locator("html")).toHaveAttribute("data-display", "clear");
  await page.reload();
  await expect(page.getByRole("switch", { name: "Clear Mode" })).toBeChecked();
}

test.describe("Clear Mode", () => {
  test.beforeAll(async ({ request }) => {
    await setFlag(request, "profile_settings", true);
    await setFlag(request, "clear_mode", true);
  });
  test.afterAll(async ({ request }) => {
    await setFlag(request, "clear_mode", true);
    await (await apiSession(request, DEMO.email, DEMO.password)).patch({ display_mode: "standard" });
    await setFlag(request, "clear_mode", false);
    await setFlag(request, "profile_settings", false);
  });

  for (const run of [{ name: "", flags: [] as string[], profile: undefined as Record<string, unknown> | undefined }, ...EXTRA_FLAG_RUNS]) {
    for (const theme of ["dark", "light"] as const) {
      test(`odds, value and tracker screens in Clear Mode have no serious WCAG 2.2 AA violations, ${theme} theme${run.name ? `, ${run.name}` : ""}`, async ({ page, request }) => {
        test.setTimeout(180_000);
        for (const flag of run.flags) await setFlag(request, flag, true);
        try {
          if (run.profile) await (await apiSession(request, DEMO.email, DEMO.password)).patch(run.profile);
          await page.addInitScript((value) => {
            try {
              localStorage.setItem("ov-theme", value);
              localStorage.setItem("ov-autorefresh", "off");
            } catch {}
          }, theme);
          // The demo account has open and settled bets, so the tracker pages show their tables and charts.
          await logIn(page, DEMO.email, DEMO.password, "/app/settings");
          await switchClearOn(page);
          const game = await firstGame(request);
          for (const screen of SCREENS) {
            const path = screen.replace("{game}", game);
            await page.goto(path);
            await expect(page.locator("h1")).toHaveCount(1);
            await auditClear(page, path);
          }
        } finally {
          for (const flag of run.flags) await setFlag(request, flag, false);
        }
      });
    }
  }

  test("what the page actually announces, with a controlled clock", async ({ page, request }) => {
    test.setTimeout(120_000);
    const email = await signUp(page, "clear-announce");
    const other = await apiSession(request, email);
    await other.patch({ display_mode: "clear", odds_format: "american" });
    await page.addInitScript(() => {
      try {
        localStorage.setItem("ov-autorefresh", "off");
      } catch {}
    });
    await page.clock.install();
    await page.goto(`/app/games/${await firstGame(request)}`);
    const T0 = Date.now() + 60_000;
    await page.clock.pauseAt(T0);

    const region = page.locator("[data-clear-announcer]");
    await expect(page.locator('[data-clear-announcer][aria-live="polite"]')).toHaveCount(1);
    await expect(region).toHaveText("");
    // Every text the region takes, with the (controlled) time it took it.
    await page.evaluate(() => {
      const node = document.querySelector("[data-clear-announcer]")!;
      const log: [number, string][] = [];
      (window as unknown as { __spoken: [number, string][] }).__spoken = log;
      new MutationObserver(() => {
        const text = node.textContent ?? "";
        if (text) log.push([Date.now(), text]);
      }).observe(node, { childList: true, subtree: true, characterData: true });
    });
    const spoken = () => page.evaluate(() => (window as unknown as { __spoken: [number, string][] }).__spoken);
    // React flushes its effects in a task: two message-channel round trips are later than that (the clock is paused,
    // and message channels are not part of it).
    const settle = () =>
      page.evaluate(async () => {
        for (let i = 0; i < 2; i += 1) {
          await new Promise((resolve) => {
            const channel = new MessageChannel();
            channel.port1.onmessage = resolve;
            channel.port2.postMessage(0);
          });
        }
      });

    const table = page.getByRole("table", { name: /prices by sportsbook/i });
    // Rows of books with the market open: their prices, and so their summaries, change with the odds format.
    const rows = table.locator("tbody tr").filter({ has: page.locator(".num.font-medium") });
    const r1 = rows.nth(0);
    const r2 = rows.nth(1);
    const prices = (row: Locator) => row.locator(".num.font-medium").allInnerTexts();
    const name = (row: Locator) => row.locator("th").first().evaluate((th) => th.firstChild?.textContent ?? "");
    const changeFormat = async (format: "american" | "decimal", row: Locator) => {
      await other.patch({ odds_format: format });
      await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
      await expect(row.locator(".num.font-medium").first()).toHaveText(format === "decimal" ? /^\d+\.\d{2}$/ : /^[+−]\d+$/);
      await settle();
    };
    const sayingRow = async (row: Locator) => {
      const [book, shown] = [await name(row), await prices(row)];
      return (text: string) => text.startsWith(`Updated: ${book}: `) && shown.every((price) => text.includes(price));
    };

    // 1. Focus alone says nothing.
    await expect(rows).not.toHaveCount(0);
    await r1.focus();
    await settle();
    await expect(region).toHaveText("");

    // 2. A change on the focused row is spoken at once.
    await changeFormat("decimal", r1);
    await expect(region).toHaveText(/^Updated: /);
    const first = (await region.textContent()) ?? "";
    expect((await sayingRow(r1))(first), first).toBe(true);

    // 3. Four seconds later another change waits: the region is unchanged.
    await page.clock.runFor(4_000);
    await changeFormat("american", r1);
    await expect(region).toHaveText(first);

    // 4. Ten seconds after the first announcement, the row's latest summary is spoken.
    await page.clock.runFor(6_000);
    await settle();
    const second = (await region.textContent()) ?? "";
    expect(second).not.toBe(first);
    expect((await sayingRow(r1))(second), second).toBe(true);

    // 5. Another row has its own window, and the first row is never spoken again once focus left it.
    await r2.focus();
    await changeFormat("decimal", r2);
    await expect(region).not.toHaveText(second);
    const third = (await region.textContent()) ?? "";
    expect((await sayingRow(r2))(third), third).toBe(true);

    // 6. With focus outside the table nothing is spoken, however long the page waits.
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await changeFormat("american", r2);
    await page.clock.runFor(20_000);
    await settle();

    // 7. Exactly these three announcements, at these times.
    expect(await spoken()).toEqual([
      [T0, first],
      [T0 + 10_000, second],
      [T0 + 10_000, third],
    ]);

    // A row that is a tab stop never holds a link or a button.
    await expect(page.locator('[data-announced-row][tabindex="0"]').filter({ has: page.locator("a, button") })).toHaveCount(0);
  });

  test("best and stale prices are text in Clear Mode", async ({ page, request }) => {
    const email = await signUp(page, "clear-labels");
    await (await apiSession(request, email)).patch({ display_mode: "clear" });
    await page.addInitScript(() => {
      try {
        localStorage.setItem("ov-autorefresh", "off");
      } catch {}
    });
    // `minimum`: the synthetic value screen can have no rows for a while (no price above the consensus), so it is
    // compared as it is; the game page and the board always have best prices, so there it must be at least one.
    const checkLabels = async (selector: string, expected: () => Promise<number>, text: string, minimum = 1) => {
      // The synthetic board moves with time, so the page and the API are read again until they agree. After each reload
      // the labels are counted once the page body is on screen: until then they are in the document but hidden.
      await expect
        .poll(
          async () => {
            await page.reload();
            await bodyShown(page);
            const shown = await page.locator(`${selector}:visible`).count();
            const wanted = await expected();
            const mode = await page.locator("html").getAttribute("data-display");
            return shown === wanted && wanted >= minimum ? "same" : `page ${shown}, API ${wanted}, display ${mode}`;
          },
          { message: `${selector} on ${new URL(page.url()).pathname}`, timeout: 20_000 },
        )
        .toBe("same");
      for (const marked of await page.locator(`${selector}:visible`).all()) await expect(marked).toContainText(text);
    };

    type Board = { books: { status: string; is_stale: boolean; outcomes: { is_best: boolean }[] }[] };
    const oddsOf = async (id: string) => (await (await request.get(`${API}/v1/events/${id}/odds?market=moneyline`)).json()) as Board;
    // A game with an open stale book, so the stale check counts at least one (a book can be suspended on a game).
    let game = "";
    for (const event of ((await (await request.get(`${API}/v1/events?status=upcoming`)).json()) as { id: string }[]).slice(0, 8)) {
      if ((await oddsOf(event.id)).books.some((b) => b.status === "open" && b.is_stale)) {
        game = event.id;
        break;
      }
    }
    expect(game, "an upcoming game has an open stale book").not.toBe("");
    await page.goto(`/app/games/${game}`);
    const odds = () => oddsOf(game);
    await checkLabels("[data-best]", async () => (await odds()).books.filter((b) => b.status === "open").flatMap((b) => b.outcomes).filter((o) => o.is_best).length, "Best price");
    for (const marked of await page.locator("[data-best]:visible").all()) await expect(marked.locator("svg[aria-hidden='true']")).toHaveCount(1);
    await checkLabels("[data-stale]", async () => (await odds()).books.filter((b) => b.status === "open" && b.is_stale).length, "Stale");

    await page.goto("/app/odds?league=nba&market=moneyline");
    await checkLabels(
      "[data-best]",
      async () => {
        const events = ((await (await request.get(`${API}/v1/events?league=nba`)).json()) as { id: string; status: string }[]).filter((e) => e.status !== "final").slice(0, 12);
        const boards = await Promise.all(events.map(async (e) => (await (await request.get(`${API}/v1/events/${e.id}/odds?market=moneyline`)).json()) as { best: unknown[] }));
        return boards.reduce((sum, board) => sum + board.best.length, 0);
      },
      "Best price",
    );

    await page.goto("/app/value");
    await checkLabels("[data-best]", async () => ((await (await request.get(`${API}/v1/value?min_edge=0`)).json()) as { rows: unknown[] }).rows.length, "Best price", 0);
  });

  test("a focused row is not hidden under the header or the bottom bar", async ({ page, request }, testInfo) => {
    test.skip(testInfo.project.name !== "mobile", "the bottom bar is on phones");
    const email = await signUp(page, "clear-focus");
    await (await apiSession(request, email)).patch({ display_mode: "clear" });
    await page.goto(`/app/games/${await firstGame(request)}`);
    const rows = page.getByRole("table", { name: /prices by sportsbook/i }).locator("tbody tr");
    const last = rows.last();
    // Put the last row half under the bottom bar, then reach it with the keyboard from the row before it.
    await last.evaluate((row) => {
      const box = row.getBoundingClientRect();
      window.scrollBy(0, box.bottom - window.innerHeight + 20);
    });
    await rows.nth((await rows.count()) - 2).evaluate((row) => (row as HTMLElement).focus({ preventScroll: true }));
    await page.keyboard.press("Tab");
    await expect(last).toBeFocused();
    const [row, nav, header] = await Promise.all([last.boundingBox(), page.locator("nav[aria-label='App']").last().boundingBox(), page.locator("header").first().boundingBox()]);
    expect(row && nav && header).toBeTruthy();
    const overlaps = (a: NonNullable<typeof row>, b: NonNullable<typeof row>) => a.y < b.y + b.height && b.y < a.y + a.height;
    expect(overlaps(row!, nav!), "row under the bottom bar").toBe(false);
    expect(overlaps(row!, header!), "row under the header").toBe(false);
  });

  test("with clear_mode off a stored Clear Mode changes nothing on the page", async ({ page, request }) => {
    const email = await signUp(page, "clear-off");
    await (await apiSession(request, email)).patch({ display_mode: "clear" });
    await setFlag(request, "clear_mode", false);
    try {
      for (const path of [`/app/games/${await firstGame(request)}`, "/app/odds", "/app/value", "/app/settings"]) {
        await page.goto(path);
        // The checks below read the page body, and the last one (no Clear Mode switch in Settings) looks for an absence.
        await bodyShown(page);
        await expect(page.locator("h1")).toHaveCount(1);
        await expect(page.locator("[data-display]")).toHaveCount(0);
        await expect(page.locator("[data-clear-announcer]")).toHaveCount(0);
        await expect(page.locator("tr[tabindex], li[tabindex], [data-announced-row], [data-best], [data-stale]")).toHaveCount(0);
      }
      await expect(page.getByRole("switch", { name: "Clear Mode" })).toHaveCount(0);
    } finally {
      await setFlag(request, "clear_mode", true);
    }
  });
});

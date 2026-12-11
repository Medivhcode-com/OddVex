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
 * Add a set here, and only here, for each item that adds elements to these screens. F10 to F15 have none yet: F10's
 * `trend_stress` shows only on the prop analyzer, which is not audited here, and the sets for F10 to F15, with the prop
 * analyzer and their own pages, are planned in the explain-coverage follow-up (F07b).
 *
 * - `flags` are switched on in this order (a flag that needs another comes after it) and off in reverse order.
 * - `profile` is sent to the demo account's profile once the flags are on. Its earlier values are put back before the
 *   flags go off.
 * - `shows` checks, on each screen and before its audit, that the set's elements are on screen. Without it a run whose
 *   flags put nothing on screen would pass without auditing anything new.
 */
const EXTRA_FLAG_RUNS: { name: string; flags: string[]; profile?: Record<string, unknown>; shows?: (page: Page, screen: string) => Promise<void> }[] = [
  { name: "with Dollar View", flags: ["dollar_view"], profile: { dollar_view: true }, shows: showsDollarView },
  { name: "with Tap to Explain", flags: ["calculation_provenance", "tap_to_explain"], shows: showsTapToExplain },
  { name: "with Consensus Stress Test", flags: ["consensus_stress"], shows: showsConsensusStress },
  {
    name: "with F01 to F09 together",
    // F01 to F07 and F09, with the flags their pages read (F08 is Clear Mode itself). `snapshot_archive` comes before
    // `leak_report`, which needs it for its link, and `records_pack` before `tax_estimate`. `snapshot_archive`, `today`,
    // `tax_estimate` and `calculation_provenance` add nothing to these screens on their own, so nothing is checked for
    // them. A value row then holds an amount per $100, explainable figures and a stress test at once; the stress test
    // is opened last, after the other checks have read the row.
    flags: ["check_my_bet", "snapshot_archive", "sync_inbox", "leak_report", "today", "records_pack", "tax_estimate", "dollar_view", "calculation_provenance", "tap_to_explain", "consensus_stress"],
    profile: { dollar_view: true },
    shows: async (page, screen) => {
      await showsEntryPoints(page, screen);
      await showsDollarView(page, screen);
      await showsTapToExplain(page, screen);
      await showsConsensusStress(page, screen);
    },
  },
];

/** The caption of a screen in F06 Dollar View (`DOLLAR_CAPTION` in src/lib/dollar-view.ts). */
const DOLLAR_CAPTION = "Dollar View: amounts per $100 risked. Change it in Settings.";

/** An entry of SCREENS without its query: which screen it is. */
const screenOf = (screen: string) => screen.split("?")[0];

/**
 * The value rows on screen (cards on a phone, table rows from tablet width), or null when nothing qualifies. Synthetic
 * value rows come and go, and the filtered screen usually has none (docs/features/f08.md gives the samples): a screen
 * without rows has no figure, amount or stress test.
 */
async function valueRows(page: Page): Promise<Locator | null> {
  const panel = page.getByRole("region", { name: "Prices above the consensus" });
  const rows = panel.locator("[data-announced-row]").filter({ visible: true });
  const empty = panel.getByText("Nothing qualifies right now");
  await expect(empty.or(rows.first())).toBeVisible();
  return (await empty.isVisible()) ? null : rows;
}

/** F06 Dollar View: the caption and an amount per $100 on each screen that restates prices, and its switch, on, in Settings. */
async function showsDollarView(page: Page, screen: string) {
  const main = page.getByRole("main");
  if (screenOf(screen) === "/app/settings") {
    const toggle = page.getByRole("switch", { name: "Dollar View" });
    await expect(toggle, `${screen}: the Dollar View switch`).toBeVisible();
    await expect(toggle, `${screen}: the Dollar View switch`).toBeChecked();
    return;
  }
  // Analytics restates no price (its request is not one of Dollar View's), and a value screen without rows has none.
  if (screenOf(screen) === "/app/tracker/analytics" || (screenOf(screen) === "/app/value" && !(await valueRows(page)))) return;
  const caption = main.getByTestId("dollar-caption");
  await expect(caption, `${screen}: the Dollar View caption`).toBeVisible();
  await expect(caption, `${screen}: the Dollar View caption`).toHaveText(DOLLAR_CAPTION);
  await expect(main.getByTestId("dollar-amounts").filter({ visible: true }).first(), `${screen}: an amount per $100`).toBeVisible();
}

/**
 * F07 Tap to Explain: explainable figures. They are links on the odds, game and value screens (they open the screen
 * in explanation mode) and buttons on the tracker screens; a value row also has "Why is this here?". Settings has no
 * figure.
 */
async function showsTapToExplain(page: Page, screen: string) {
  const main = page.getByRole("main");
  if (screenOf(screen) === "/app/settings") return;
  if (screenOf(screen) === "/app/value") {
    const rows = await valueRows(page);
    if (!rows) return;
    await expect(rows.first().locator("a[data-explain-id]").first(), `${screen}: an explainable figure`).toBeVisible();
    await expect(rows.first().getByText("Why is this here?"), `${screen}: why the row is here`).toBeVisible();
    return;
  }
  const figure = screenOf(screen).startsWith("/app/tracker") ? "button[data-explain-id]" : "a[data-explain-id]";
  await expect(main.locator(figure).filter({ visible: true }).first(), `${screen}: an explainable figure`).toBeVisible();
}

/**
 * F01 Check My Bet's entry in the app navigation, on every screen, and on the tracker the links of F02 Sync &
 * Settlement Inbox, F03 Leak Report (with `snapshot_archive`) and F05 Records Pack & Tax Center.
 */
async function showsEntryPoints(page: Page, screen: string) {
  // The sidebar on a desktop. On a phone, the bottom bar's More sheet: opened to look, then closed again, so the
  // audit sees the screen as the other runs do. It is opened with the keyboard, not a tap: with `profile_settings` on,
  // the demo account's header is wider than the phone, so the emulated screen leaves the bar partly below its edge,
  // where a tap lands on the page.
  const more = page.locator("nav[aria-label='App'] summary", { hasText: "More" });
  const phone = await more.isVisible();
  const toggleMore = async () => {
    await more.focus();
    await page.keyboard.press("Enter");
  };
  if (phone) await toggleMore();
  const entry = page.getByRole("navigation", { name: "App" }).getByRole("link", { name: "Check my bet", exact: true }).filter({ visible: true });
  await expect(entry, `${screen}: Check my bet in the app navigation`).toBeVisible();
  if (phone) {
    await toggleMore();
    await more.blur();
  }
  await expect(page.locator("nav[aria-label='App'] details[open]"), `${screen}: the More sheet is closed again`).toHaveCount(0);
  if (screenOf(screen) !== "/app/tracker") return;
  for (const name of ["Sync inbox", "Leak Report", "Records and tax"]) {
    await expect(page.getByRole("main").getByRole("link", { name, exact: true }), `${screen}: ${name}`).toBeVisible();
  }
}

/**
 * F09 Consensus Stress Test: a stress test under each row of a value screen with rows. The first one is opened from the
 * keyboard, so the audit reads its table. On a phone the table scrolls sideways, and axe leaves the contrast of the
 * cells out of view for review, which the audit does not fail on (docs/features/f08.md, Limits). The other screens
 * show none.
 */
async function showsConsensusStress(page: Page, screen: string) {
  if (screenOf(screen) !== "/app/value" || !(await valueRows(page))) return;
  const disclosure = page.getByRole("main").getByTestId("consensus-stress").filter({ visible: true }).first();
  await expect(disclosure, `${screen}: a stress test`).toBeVisible();
  await disclosure.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(disclosure.getByRole("table"), `${screen}: the open stress test's table`).toBeVisible();
}

async function apiSession(request: APIRequestContext, email: string, password = PASSWORD) {
  const response = await request.post(`${API}/v1/auth/login`, { data: { email, password } });
  expect(response.ok(), `${email} signs in through the API`).toBe(true);
  const headers = { authorization: `Bearer ${(await response.json()).access_token}` };
  return {
    get: async (): Promise<Record<string, unknown>> => {
      const answer = await request.get(`${API}/v1/me/profile`, { headers });
      expect(answer.ok(), `GET /v1/me/profile: ${answer.status()}`).toBe(true);
      return answer.json();
    },
    patch: async (body: Record<string, unknown>) => {
      const answer = await request.patch(`${API}/v1/me/profile`, { data: body, headers });
      expect(answer.ok(), `PATCH ${JSON.stringify(body)}: ${answer.status()}`).toBe(true);
      return answer.json();
    },
  };
}

/**
 * Leaves the shared e2e API as a run found it, for the spec files that run after this one: the profile's earlier values
 * first, while the run's flags are still on (the API refuses `dollar_view` while its flag is off), then the flags off in
 * reverse order. Each step is tried even when an earlier one fails; the first failure is raised at the end.
 */
async function undoRun(request: APIRequestContext, flags: string[], profile: { session: Awaited<ReturnType<typeof apiSession>>; before: Record<string, unknown> } | null) {
  const failures: unknown[] = [];
  const attempt = async (step: () => Promise<unknown>) => {
    try {
      await step();
    } catch (error) {
      failures.push(error);
    }
  };
  if (profile) await attempt(() => profile.session.patch(profile.before));
  for (const flag of [...flags].reverse()) await attempt(() => setFlag(request, flag, false));
  if (failures.length) throw failures[0];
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

  // The undo of the audit run in progress. Its `finally` runs it. A run that times out reaches its `finally` only once
  // Playwright has closed the request context, so this hook, which Playwright runs before that, runs it first.
  let undoPending: (() => Promise<void>) | null = null;
  test.afterEach(async () => {
    const undo = undoPending;
    undoPending = null;
    if (undo) await undo();
  });

  // The audit with no other item's flag on, then once with each set of EXTRA_FLAG_RUNS.
  const runs: typeof EXTRA_FLAG_RUNS = [{ name: "", flags: [] }, ...EXTRA_FLAG_RUNS];
  for (const run of runs) {
    for (const theme of ["dark", "light"] as const) {
      test(`odds, value and tracker screens in Clear Mode have no serious WCAG 2.2 AA violations, ${theme} theme${run.name ? `, ${run.name}` : ""}`, async ({ page, request }) => {
        test.setTimeout(180_000);
        let profile: Parameters<typeof undoRun>[2] = null;
        // Runs once, whichever of the `finally` and the hook above calls it first.
        let undone: Promise<void> | null = null;
        const undo = () => (undone ??= undoRun(request, run.flags, profile));
        undoPending = undo;
        try {
          for (const flag of run.flags) await setFlag(request, flag, true);
          if (run.profile) {
            const session = await apiSession(request, DEMO.email, DEMO.password);
            const now = await session.get();
            for (const key of Object.keys(run.profile)) expect(now, `the profile holds ${key} once the set's flags are on`).toHaveProperty(key);
            profile = { session, before: Object.fromEntries(Object.keys(run.profile).map((key) => [key, now[key]])) };
            await session.patch(run.profile);
          }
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
            await run.shows?.(page, screen);
            await auditClear(page, path);
          }
        } finally {
          undoPending = null;
          await undo();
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

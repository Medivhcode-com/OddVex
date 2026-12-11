import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "./fixtures";
import { API, setFlag, signUp } from "./helpers";
import type { Locator } from "@playwright/test";

/**
 * F07 Tap to Explain: the explanation dialog looks and behaves the same wherever a figure is tapped. Most figures sit
 * in a table cell set in the number font and aligned right; the dialog must not take that style from the cell
 * (it is attached to the document, not to the figure's cell), must cover the window with its backdrop, keep focus
 * inside, close on Escape and on Close, and hand focus back to the figure.
 */

test.beforeAll(async ({ request }) => {
  // tap_to_explain requires calculation_provenance: switch them on in that order.
  await setFlag(request, "calculation_provenance", true);
  await setFlag(request, "tap_to_explain", true);
});

test.afterAll(async ({ request }) => {
  await setFlag(request, "tap_to_explain", false);
  await setFlag(request, "calculation_provenance", false);
});

/** What explanation mode says when no figure on the page has the id in `?explain=` (F07). */
const GONE = "That figure is no longer on this screen.";

/** The explanation dialog: open, loaded, styled like the page body and not like the cell it explains. */
async function expectDialogLooksRight(page: Page) {
  const dialog = page.getByRole("dialog");
  await expect(dialog).toHaveCount(1);
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Data as of")).toBeVisible();
  // The dialog shows once the page has hydrated, and so has the check for the figure: no notice that it is gone.
  await expect(page.getByText(GONE)).toHaveCount(0);

  const look = await dialog.evaluate((element) => {
    const body = getComputedStyle(document.body);
    const text = element.querySelector("h2") as HTMLElement;
    const line = element.querySelector("p:not([class*='text-muted'])") as HTMLElement | null;
    const number = element.querySelector(".num") as HTMLElement | null;
    return {
      cell: element.closest("td, th, table, [class~='num'], [class~='text-right']") !== null,
      attached: element.parentElement === document.body,
      bodyAlign: body.textAlign,
      bodyFont: body.fontFamily,
      dialogAlign: getComputedStyle(element).textAlign,
      bodyWrap: body.whiteSpace,
      dialogWrap: getComputedStyle(element).whiteSpace,
      headingAlign: getComputedStyle(text).textAlign,
      headingFont: getComputedStyle(text).fontFamily,
      lineAlign: line ? getComputedStyle(line).textAlign : null,
      lineFont: line ? getComputedStyle(line).fontFamily : null,
      numberFont: number ? getComputedStyle(number).fontFamily : null,
    };
  });
  expect.soft(look.cell, "the dialog is not inside a table cell or a number-styled element").toBe(false);
  expect.soft(look.attached, "the dialog is attached to the document body").toBe(true);
  expect.soft(look.dialogAlign, "the dialog's text alignment").toBe(look.bodyAlign);
  expect.soft(look.dialogWrap, "the dialog's line wrapping").toBe(look.bodyWrap);
  expect.soft(look.headingAlign, "the heading's text alignment").toBe(look.bodyAlign);
  expect.soft(look.headingFont, "the heading's font").toBe(look.bodyFont);
  if (look.lineAlign !== null) {
    expect.soft(look.lineAlign, "the text's alignment").toBe(look.bodyAlign);
    expect.soft(look.lineFont, "the text's font").toBe(look.bodyFont);
  }
  // The number styles stay on the numbers.
  expect.soft(look.numberFont, "a number inside the dialog").not.toBeNull();
  expect.soft(look.numberFont).not.toBe(look.bodyFont);

  // The backdrop covers the whole window: every corner of the window hits the modal dialog (or its backdrop), also
  // with the page behind it scrolled to its end (a full-page screenshot paints the fixed backdrop over the first
  // window only; in the browser it stays over the window wherever the page is scrolled).
  const corners = await page.evaluate(async () => {
    window.scrollTo(0, document.documentElement.scrollHeight);
    await new Promise((resolve) => requestAnimationFrame(resolve));
    const dialogElement = document.querySelector("dialog[open]");
    const w = window.innerWidth;
    const h = window.innerHeight;
    return [
      [1, 1],
      [w - 2, 1],
      [1, h - 2],
      [w - 2, h - 2],
    ].map(([x, y]) => {
      const hit = document.elementFromPoint(x, y);
      return hit !== null && dialogElement !== null && (hit === dialogElement || dialogElement.contains(hit));
    });
  });
  expect.soft(corners, "the backdrop covers each corner of the window").toEqual([true, true, true, true]);

  // No sideways page scroll with the dialog open.
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect.soft(overflow, "sideways page scroll with the dialog open").toBeLessThanOrEqual(0);

  // Focus is in the dialog and stays there.
  const inside = () => page.evaluate(() => document.querySelector("dialog[open]")?.contains(document.activeElement) ?? false);
  expect.soft(await inside(), "focus moved into the dialog").toBe(true);
  for (let i = 0; i < 6; i++) {
    await page.keyboard.press("Tab");
    const where = await page.evaluate(() => {
      const active = document.activeElement;
      return { inDialog: document.querySelector("dialog[open]")?.contains(active) ?? false, isBody: active === document.body || active === null };
    });
    // Leaving the last control of a modal dialog passes through the browser's own controls (the body is active
    // then); it never lands on the page behind the dialog.
    expect.soft(where.inDialog || where.isBody, `Tab ${i + 1} stays in the dialog`).toBe(true);
  }
}

/** Escape and Close each close the dialog and give focus back to the figure. */
async function expectClosesAndReturnsFocus(page: Page, figure: Locator) {
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(figure).toBeFocused();

  await figure.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").getByText("Data as of")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(figure).toBeFocused();
}

/**
 * A market screen: the first explainable figure in a table cell is a link to `?explain=<id>`; following it opens the
 * same screen in explanation mode with that figure's dialog. Returns the figure (now a button) for the close checks.
 */
async function openFromCell(page: Page, cell: Locator) {
  const link = cell.locator("a[data-explain-id]").filter({ visible: true }).first();
  await expect(link).toBeVisible();
  const id = (await link.getAttribute("data-explain-id"))!;
  const screen = new URL(page.url()).pathname;
  await link.click();
  // The same screen with this figure's id: a notice that follows is then about this figure on this screen.
  await expect(page).toHaveURL((url) => url.pathname === screen && url.searchParams.get("explain") === id);
  await expect(page.getByText("Explanations are on.")).toBeVisible();
  return page.locator(`button[data-explain-id="${id.replace(/"/g, '\\"')}"]`).filter({ visible: true });
}

test.describe("Tap to Explain: the dialog", () => {
  test("from the game page's odds table: body style, full-window backdrop, focus kept and returned", async ({ page, request }) => {
    const upcoming = ((await (await request.get(`${API}/v1/events?status=upcoming`)).json()) as { id: string; best_moneyline: unknown }[]).filter(
      (event) => event.best_moneyline,
    );
    await page.goto(`/app/games/${upcoming[0].id}`);
    const cell = page.locator("main td").filter({ has: page.getByLabel(/^No-vig consensus probability, /) }).first();
    const figure = await openFromCell(page, cell);
    await expectDialogLooksRight(page);
    // The open dialog passes the same automated accessibility rules as the pages (e2e/a11y.spec.ts).
    const audit = await new AxeBuilder({ page }).include("dialog[open]").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(audit.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("from the odds screen's board", async ({ page }) => {
    await page.goto("/app/odds");
    // The board is a grid of number cells (number font, aligned right), not a table.
    const figure = await openFromCell(page, page.getByRole("main"));
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("from the props board and the prop analyzer", async ({ page, request }) => {
    const board = (await (await request.get(`${API}/v1/props?league=nba`)).json()) as { player: { id: string }; market: string }[];
    await page.goto("/app/props?league=nba");
    let figure = await openFromCell(page, page.locator("main td").filter({ has: page.locator("a[data-explain-id]") }).first());
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);

    await page.goto(`/app/props/${board[0].player.id}?market=${board[0].market}`);
    figure = await openFromCell(page, page.locator("main td").filter({ has: page.locator("a[data-explain-id]") }).first());
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("from the value screen", async ({ page }) => {
    // Synthetic value rows come and go within seconds: each book's quote is re-timed every 15 seconds and priced at
    // that time, so best prices and the consensus move. Without explanations the screen may show rows the API cached up
    // to 10 seconds earlier, and explanation mode reads the provider again, so the figure followed can be gone by then.
    // The banner then says so and nothing opens. The test checks that, and then explains a figure that is on the screen
    // in explanation mode: its record is on the page, so its dialog needs no second read of the screen's data. When no
    // row qualifies, the test reads the screen again for up to a minute, and is skipped only if none does.
    test.setTimeout(120_000);
    const panel = page.getByRole("region", { name: "Prices above the consensus" });
    const empty = panel.getByText("Nothing qualifies right now");
    const dialog = page.getByRole("dialog");
    const links = panel.locator("a[data-explain-id]").filter({ visible: true });
    const buttons = panel.locator("button[data-explain-id]").filter({ visible: true });

    await page.goto("/app/value");
    await expect(empty.or(links.first())).toBeVisible();
    let figure: Locator | null = null;
    if (await links.first().isVisible()) {
      const followed = await openFromCell(page, panel);
      await expect(dialog.or(page.getByText(GONE))).toBeVisible();
      if (await dialog.isVisible()) {
        figure = followed;
      } else {
        await expect(followed).toHaveCount(0);
        await expect(dialog).toHaveCount(0);
      }
    }
    if (figure === null) {
      const until = Date.now() + 60_000;
      for (;;) {
        await page.goto("/app/value?explain=1");
        await expect(empty.or(buttons.first())).toBeVisible();
        if (await buttons.first().isVisible()) break;
        test.skip(Date.now() > until, "Synthetic value rows come and go; none qualified for a minute.");
        await page.waitForTimeout(5_000);
      }
      figure = buttons.first();
      await figure.click();
    }
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("a figure that is no longer on the screen: the banner says so and opens nothing", async ({ page }) => {
    // An id no figure has, as after a row leaves the value screen or a line moves between the two loads.
    const id = encodeURIComponent("value-card:evt_gone:moneyline:home|edge");
    for (const path of ["/app/value", "/app/odds"]) {
      await page.goto(`${path}?explain=${id}`);
      const banner = page.getByRole("status").filter({ hasText: "Explanations are on." });
      await expect(banner).toBeVisible();
      // Inside the banner, a status region: it is announced.
      await expect(banner.getByText(GONE)).toBeVisible();
      await expect(page.getByRole("dialog")).toHaveCount(0);
    }
    // Refresh opens explanation mode for no figure in particular: nothing is missing. A figure's dialog opens only
    // once the page has hydrated, after the check, so the notice would be there by then.
    await page.goto("/app/odds?explain=1");
    await expect(page.getByText("Explanations are on.")).toBeVisible();
    const figure = page.getByRole("main").locator("button[data-explain-id]").filter({ visible: true }).first();
    await figure.click();
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("Back into explanation mode: no notice for a figure that is on the screen", async ({ page }) => {
    await page.goto("/app/odds");
    const figure = await openFromCell(page, page.getByRole("main"));
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    // From here on, count every time the notice is put on the page: a wrong one would be there for a frame only.
    await page.evaluate((text) => {
      const seen = window as unknown as { goneShown: number };
      seen.goneShown = 0;
      new MutationObserver((records) => {
        for (const record of records) for (const node of record.addedNodes) if ((node.textContent ?? "").includes(text)) seen.goneShown += 1;
      }).observe(document.body, { childList: true, subtree: true, characterData: true });
    }, GONE);
    // A market filter is a link that leaves explanation mode without loading a new page; Back returns the same way,
    // so the page and its check stay mounted while the id in `?explain=` changes.
    await page.getByRole("navigation", { name: "Market" }).locator("a:not([aria-current])").first().click();
    await expect(page).not.toHaveURL(/[?&]explain=/);
    await expect(page.getByText("Explanations are on.")).toHaveCount(0);
    await page.goBack();
    await expect(page).toHaveURL(/[?&]explain=/);
    await expect(page.getByText("Explanations are on.")).toBeVisible();
    await expect(figure).toBeVisible();
    // Still the same page: a new one would have no count.
    expect(await page.evaluate(() => (window as unknown as { goneShown?: number }).goneShown)).toBe(0);
  });

  test("from the tracker's summary and breakdown table", async ({ page }) => {
    await signUp(page, "explain");
    const leg = { selection: "Explain pick", market: "moneyline", odds: "-110" };
    for (const result of ["won", "lost"]) {
      const made = await page.request.post("/api/ov/v1/bets", { data: { bet_type: "straight", stake: 10, sportsbook: "Northline", legs: [leg] } });
      expect(made.status()).toBe(201);
      expect((await page.request.post(`/api/ov/v1/bets/${(await made.json()).id}/settle`, { data: { result } })).ok()).toBe(true);
    }
    await page.goto("/app/tracker");
    // A summary figure (the ROI in the performance panel).
    let figure = page.getByRole("button", { name: /^ROI: / }).first();
    await figure.click();
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
    // A figure in a breakdown table cell.
    figure = page.locator("main td button[data-explain-id]").filter({ visible: true }).first();
    await figure.click();
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });

  test("from a calculator's result table", async ({ page }) => {
    await page.goto("/app/tools");
    await page.getByRole("button", { name: "Remove the vig" }).click();
    const figure = page.getByRole("table", { name: "No-vig result" }).locator("td button[data-explain-id]").first();
    await expect(figure).toBeVisible();
    await figure.click();
    await expectDialogLooksRight(page);
    await expectClosesAndReturnsFocus(page, figure);
  });
});

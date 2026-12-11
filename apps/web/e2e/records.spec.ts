import { readFile } from "node:fs/promises";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "./fixtures";
import { bodyShown, setFlag, sidewaysOverflow, signUp } from "./helpers";

/**
 * F05 records pack on the web: import a synthetic statement, read the report, download the PDF. Fictional
 * sportsbooks only (`data/fixtures/records`).
 */
test.describe.configure({ mode: "serial" });

const STATEMENT = path.resolve(__dirname, "../../../data/fixtures/records/statement_a_2026_q1.csv");
const PAGE = "/app/tracker/records?tz=America/New_York&year=2026";

test.describe("records pack", () => {
  test.beforeAll(async ({ request }) => setFlag(request, "records_pack", true));
  test.afterAll(async ({ request }) => setFlag(request, "records_pack", false));

  test("imports a statement, shows the year and downloads the packet", async ({ page }) => {
    await signUp(page, "records");
    await expect(page.getByRole("link", { name: "Records and tax" })).toBeVisible();
    await page.goto(PAGE);
    await expect(page.getByRole("heading", { level: 1, name: "Records and tax" })).toBeVisible();

    await page.getByLabel("CSV file").setInputFiles(STATEMENT);
    await expect(page.getByRole("status").filter({ hasText: "9 data rows found" })).toBeVisible();
    await page.getByLabel("Name for this file").fill("Fixture Book A, first quarter");
    await page.getByLabel("First day it covers").fill("2026-01-01");
    await page.getByLabel("Last day it covers").fill("2026-03-31");
    await page.getByLabel("Date format").selectOption("us");
    await page.getByLabel("Date column").selectOption("Date");
    await page.getByLabel("Profit column").selectOption("Net");
    await page.getByLabel("Sportsbook, as in your tracker").fill("Fixture Book A");
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByRole("status").filter({ hasText: "Imported 9 lines" })).toBeVisible();

    await expect(page.getByText("Fixture Book A, 2026-01-01 to 2026-03-31, 9 lines")).toBeVisible();
    const books = page.getByRole("table", { name: /^Winnings, losses and net by sportsbook/ });
    await expect(books.getByRole("rowheader", { name: "Fixture Book A" })).toBeVisible();
    await expect(books.getByText("Differs from the statement")).toBeVisible();
    await expect(page.getByRole("table", { name: "Missing periods by sportsbook" })).toBeVisible();

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download PDF" }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe("oddvex-records-2026.pdf");
    const bytes = await readFile(await file.path());
    expect(bytes.subarray(0, 8).toString("latin1")).toBe("%PDF-1.4");

    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
    expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(0);
  });

  test("is not there while its flag is off", async ({ page, request }) => {
    await setFlag(request, "records_pack", false);
    await signUp(page, "records-off");
    await bodyShown(page);
    await expect(page.getByRole("link", { name: "Records and tax" })).toHaveCount(0);
    const response = await page.goto(PAGE);
    expect(response?.status()).toBe(404);
    await setFlag(request, "records_pack", true);
  });
});

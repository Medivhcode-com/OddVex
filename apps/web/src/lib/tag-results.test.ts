import { readFileSync } from "node:fs";
import path from "node:path";
import { createElement, type ComponentProps } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ExplainRoot } from "@/components/app/explain";
import { TagResults } from "@/components/app/tag-results";
import { betsQuery, clvCount, importSummary, NO_SPREAD, notEnoughData, readTagParam, roiCount, tagNames, unpricedText } from "@/lib/bet-tags";
import type { TagResults as Results } from "@/lib/types";

type ExpectedRow = Results["tags"][number];
const EXPECTED = JSON.parse(readFileSync(path.resolve(__dirname, "../../../../data/fixtures/bet_tags/results_expected.json"), "utf8")) as {
  rows: Omit<ExpectedRow, "tag_id">[];
};

/** The API's answer for `results_account.json` (rows from `results_expected.json`), plus two rows for the other cases. */
function body(): Results {
  const rows = EXPECTED.rows.map((row, index) => ({ ...row, tag_id: `tag${index}` }) as ExpectedRow);
  rows.push({
    tag_id: "tag3", name: "Parlays", settled: 31, counted: 30, unpriced: 1, status: "ok", staked: 300, profit: -300, roi: -1,
    interval_status: "no_spread", roi_low: null, roi_high: null, clv_sample: 0, clv_status: "not_enough_data", avg_clv: null,
  } as ExpectedRow);
  return { as_of: "2026-03-14T19:30:00Z", min_settled_bets: 30, tags: rows, note: "Past results do not predict future results." } as Results;
}

function render(results: Results, explain = false): string {
  const props = { enabled: explain, open: null, base: "/app/tracker/tags" } as ComponentProps<typeof ExplainRoot>;
  return renderToStaticMarkup(createElement(ExplainRoot, props, createElement(TagResults, { results })));
}

function rowOf(html: string, name: string): string {
  const rows = html.split('data-testid="tag-result-row"').slice(1);
  const found = rows.find((row) => row.includes(`>${name}<`));
  if (!found) throw new Error(name);
  return found;
}

describe("Results by tag", () => {
  it("shows 'not enough data' for a tag under 30 counted bets, and no figure", () => {
    const html = render(body());
    const hunch = rowOf(html, "Hunch");
    expect(hunch).toContain("Not enough data (29 of 30 settled bets that count)");
    expect(hunch).not.toMatch(/\d+\.\d%/);
    expect(rowOf(html, "Boost")).toContain("Not enough data (0 of 30 settled bets that count)");
  });

  it("shows ROI over its own count and CLV over its own sample", () => {
    const own = rowOf(render(body()), "Own model");
    expect(own).toContain("ROI over 30 bets");
    expect(own).toContain("Average CLV, 31 bets with a closing price");
    expect(own).toContain("0.0%"); // roi 0
    expect(own).toContain("−36.4%");
    expect(own).toContain("+36.4%");
    expect(own).toContain("+2.5%"); // avg_clv 0.025467
  });

  it("shows a sentence instead of a zero-width range, and the bets without an amount", () => {
    const parlays = rowOf(render(body()), "Parlays");
    expect(parlays).toContain(NO_SPREAD.replace(/'/g, "&#x27;"));
    expect(parlays).toContain("1 bet has no recorded amount");
    expect(parlays).toContain("−100.0%");
    expect(parlays.match(/−100\.0%/g)).toHaveLength(1);
  });

  it("keeps the API's row order, with no sort control", () => {
    const html = render(body());
    const order = ["Boost", "Hunch", "Own model", "Parlays"].map((name) => html.indexOf(`>${name}<`));
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(html).not.toMatch(/sort|best/i);
  });

  it("wraps each figure for Tap to Explain and marks counts", () => {
    const html = render(body(), true);
    expect(html).toContain('data-explain-id="tag_results|tags[2].roi"');
    expect(html).toContain('data-explain-id="tag_results|tags[2].avg_clv"');
    expect(html).toContain('data-explain-id="tag_results|tags[2].roi_low"');
    expect(html).toContain('data-explain-exempt="count"');
  });
});

describe("the sentences", () => {
  it("count in words", () => {
    expect(notEnoughData({ counted: 29 }, 30)).toBe("Not enough data (29 of 30 settled bets that count)");
    expect(roiCount(1)).toBe("ROI over 1 bet");
    expect(clvCount(1)).toBe("Average CLV, 1 bet with a closing price");
    expect(unpricedText(2)).toBe("2 bets have no recorded amount");
    const none = { imported: 0, duplicates: 0, tags_linked_to_duplicates: 0, tags_skipped_full: 0 };
    expect(importSummary({ ...none, imported: 118, duplicates: 2 })).toBe("Imported 118 bets, skipped 2 already here");
    expect(importSummary({ ...none, imported: 1 })).toBe("Imported 1 bet");
  });

  it("say which tags went to bets already here and which a full bet did not take", () => {
    const tally = { imported: 0, duplicates: 2, tags_linked_to_duplicates: 1, tags_skipped_full: 2 };
    expect(importSummary(tally)).toBe(
      "Imported 0 bets, skipped 2 already here. Added 1 tag to bets already here. 2 tags not added to bets that already carry the most tags allowed",
    );
    expect(importSummary({ ...tally, tags_linked_to_duplicates: 3, tags_skipped_full: 1 })).toBe(
      "Imported 0 bets, skipped 2 already here. Added 3 tags to bets already here. 1 tag not added to a bet that already carries the most tags allowed",
    );
  });
});

describe("the tracker's request while bet tags is off", () => {
  it("is the request of the release before", () => {
    const base = { status: "settled", limit: 25, offset: 0 };
    expect(betsQuery(base, false, "abc")).toBe(base);
    expect(betsQuery(base, true)).toEqual({ ...base, include_tags: true });
    expect(betsQuery(base, true, "abc")).toEqual({ ...base, include_tags: true, tag: "abc" });
  });

  it("reads the tag parameter and names a bet's tags", () => {
    expect(readTagParam("0123abcd")).toBe("0123abcd");
    expect(readTagParam(["x", "y"])).toBe("x");
    expect(readTagParam("<b>")).toBeNull();
    expect(readTagParam(undefined)).toBeNull();
    expect(tagNames(["b", "a", "gone"], [{ id: "a", name: "Hunch" }, { id: "b", name: "Boost" }])).toEqual(["Boost", "Hunch"]);
    expect(tagNames(undefined, [])).toEqual([]);
  });
});

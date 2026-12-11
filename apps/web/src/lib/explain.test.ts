import { createElement, type ComponentProps, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Explainable, ExplainBanner, ExplainRoot, ExplainScope, ExplanationBody } from "@/components/app/explain";
import { OddsFormatProvider } from "@/components/app/odds-format";
import { OddsTable } from "@/components/app/odds-table";
import {
  bannerText,
  earliestAsOf,
  explainErrorMessage,
  explainHref,
  explainId,
  FIGURE_GONE,
  figurePresence,
  readExplainParam,
  unexplainedDigits,
  valuesAt,
  type Explanation,
  type Provenance,
} from "@/lib/explain";
import type { Profile } from "@/lib/profile";
import type { OddsComparison } from "@/lib/types";

describe("the explain parameter", () => {
  it("is null when absent, the id when valid and 1 otherwise", () => {
    expect(readExplainParam(undefined)).toBeNull();
    expect(readExplainParam(null)).toBeNull();
    expect(readExplainParam("odds:e1:moneyline|holds[0].hold")).toBe("odds:e1:moneyline|holds[0].hold");
    expect(readExplainParam(["value:x|rows[2].edge", "other"])).toBe("value:x|rows[2].edge");
    expect(readExplainParam("<script>")).toBe("1");
    expect(readExplainParam("")).toBe("1");
    expect(readExplainParam("a".repeat(301))).toBe("1");
  });

  it("builds and removes the link of explanation mode, keeping the rest of the query", () => {
    const id = explainId("odds:e1:spread", "books[0].outcomes[1].price");
    const href = explainHref("/app/odds?market=spread", id);
    expect(href.startsWith("/app/odds?market=spread&explain=")).toBe(true);
    expect(new URL(href, "http://x.invalid").searchParams.get("explain")).toBe(id);
    expect(explainHref(href, null)).toBe("/app/odds?market=spread");
    expect(explainHref("/app/odds?explain=1", null)).toBe("/app/odds");
  });
});

describe("reading a value by its P0.2 path", () => {
  const body = { series: [{ points: [{ price: 1 }, { price: 2 }] }, { points: [{ price: 3 }] }], hold: 0.04 };
  it("follows names and indices and stops at a trailing [*]", () => {
    expect(valuesAt(body, "hold")).toBe(0.04);
    expect(valuesAt(body, "series[0].points[1].price")).toBe(2);
    expect(valuesAt(body, "series[1].points[*]")).toEqual([{ price: 3 }]);
    // One plotted series, as P0.2's extract reads it and as the API compares it: the prices, not the points.
    expect(valuesAt(body, "series[0].points[*].price")).toEqual([1, 2]);
    expect(valuesAt({ log: [{ value: 4 }, null, { value: 6 }] }, "log[*].value")).toEqual([4, null, 6]);
    expect(valuesAt(body, "series[5].points[0].price")).toBeUndefined();
    expect(valuesAt(body, "hold.american")).toBeUndefined();
    expect(valuesAt(body, "bad path")).toBeUndefined();
  });
});

describe("messages", () => {
  it("names each refusal in plain words", () => {
    expect(explainErrorMessage(409, "explanation_mismatch", "x")).toMatch(/changed/);
    expect(explainErrorMessage(422, "unverified_provenance", "x")).toMatch(/could not be checked/);
    expect(explainErrorMessage(413, "payload_too_large", "x")).toMatch(/too much data/);
    expect(explainErrorMessage(429, "rate_limited", "x")).toMatch(/Too many/);
    expect(explainErrorMessage(0, "network", "x")).toMatch(/offline/);
    expect(explainErrorMessage(422, "unknown_path", "This path names no figure.")).toBe("This path names no figure.");
    expect(bannerText(null)).toBe("Explanations are on. Live updates are paused.");
  });

  it("writes the banner's data time for people, not as an ISO string", () => {
    const text = bannerText("2026-03-14T19:30:00Z");
    expect(text).toBe("Explanations are on. Figures as of Mar 14, 3:30 PM EDT; live updates are paused.");
    expect(text).not.toContain("2026-03-14T19:30:00Z");
    const banner = renderToStaticMarkup(createElement(ExplainBanner, { asOf: "2026-03-14T19:30:00Z", base: "/app/odds" }));
    expect(banner).toContain('<time dateTime="2026-03-14T19:30:00Z">Mar 14, 3:30 PM EDT</time>');
  });

  it("says a figure is gone only once the page has settled with no figure carrying the id", () => {
    const presence = figurePresence();
    const heard: boolean[] = [];
    const stop = presence.subscribe(() => heard.push(presence.missing()));
    // The server and the first render in the browser: nothing is settled, nothing is missing.
    expect(presence.missing()).toBe(false);
    presence.settle();
    expect(presence.missing()).toBe(true);
    // A figure that mounts later takes the notice away; its leaving does not bring it back.
    const remove = presence.add();
    expect(presence.missing()).toBe(false);
    remove();
    remove();
    expect(presence.missing()).toBe(false);
    presence.settle();
    expect(presence.missing()).toBe(false);
    expect(heard).toEqual([true, false]);
    // A listener that unsubscribed hears nothing more.
    const again = figurePresence();
    const late: boolean[] = [];
    again.subscribe(() => late.push(again.missing()))();
    again.settle();
    expect(again.missing()).toBe(true);
    expect(late).toEqual([]);
    stop();
  });

  it("counts the figures mounted when the page settles, not the ones that leave after", () => {
    // Mounted then, and still mounted: nothing is missing.
    const kept = figurePresence();
    const first = kept.add();
    kept.add();
    first();
    kept.settle();
    expect(kept.missing()).toBe(false);
    // Mounted then, gone after (the odds format changed, say): still not missing.
    const left = figurePresence();
    const only = left.add();
    left.settle();
    only();
    expect(left.missing()).toBe(false);
    // Mounted and gone again before the page settled: missing.
    const before = figurePresence();
    before.add()();
    before.settle();
    expect(before.missing()).toBe(true);
  });

  it("never renders the gone notice on the server, even for an id no figure has", () => {
    const base = "/app/value?explain=value-card%3Aevt_gone%3Amoneyline%3Ahome%7Cedge";
    const html = renderToStaticMarkup(
      createElement(
        ExplainRoot,
        { enabled: true, open: "value-card:evt_gone:moneyline:home|edge", base } as ComponentProps<typeof ExplainRoot>,
        createElement(ExplainBanner, { asOf: null, base }),
      ),
    );
    expect(html).toContain('role="status"');
    expect(html).toContain("Explanations are on.");
    expect(html).not.toContain(FIGURE_GONE);
    expect(FIGURE_GONE).toBe("That figure is no longer on this screen.");
  });

  it("takes the earliest data time of a screen's records for the banner", () => {
    expect(earliestAsOf(["2026-03-14T19:30:00Z", null, "2026-03-14T19:29:10Z", undefined, "2026-03-14T19:31:00Z"])).toBe(
      "2026-03-14T19:29:10Z",
    );
    expect(earliestAsOf([null, undefined, "not a time"])).toBeNull();
    expect(earliestAsOf([])).toBeNull();
  });
});

describe("finding numbers that are not explained", () => {
  it("skips figures, exemptions, times, titles and chart axes", () => {
    const html =
      '<p>Odds <button data-explain-id="a|b">-110</button> <span data-explain-exempt="count">3 of 4</span> ' +
      '<time dateTime="x">5 min</time> <svg><g data-chart-axis="y"><text>12</text></g></svg><br/>left 7</p>';
    expect(unexplainedDigits(html)).toEqual(["7"]);
    expect(unexplainedDigits("<script>var a = 9;</script><style>.a{width:3px}</style>")).toEqual([]);
    // React writes an apostrophe as &#x27;: markup, not a number on the screen.
    expect(unexplainedDigits("<p>Tonight&#x27;s props &#39;8&#39;</p>")).toEqual(["8"]);
  });
});

const price = (american: number, decimal: number) => ({ american, decimal, fractional: "1/1", implied_probability: 1 / decimal });

function odds(): OddsComparison {
  return {
    // F08: the table names each book row by its event (Clear Mode's spoken updates).
    event: { id: "e1" },
    market: "spread",
    books: [
      {
        sportsbook: { key: "north", name: "North" },
        status: "open",
        is_stale: false,
        last_updated: "2026-03-14T19:00:00Z",
        outcomes: [
          { key: "home", name: "Home", price: price(-110, 1.909091), is_best: true, line: -3.5 },
          { key: "away", name: "Away", price: price(-105, 1.952381), is_best: false, line: 3.5 },
        ],
      },
      {
        sportsbook: { key: "south", name: "South" },
        status: "open",
        is_stale: true,
        last_updated: null,
        outcomes: [
          { key: "home", name: "Home", price: price(-115, 1.869565), is_best: false, line: -3.5 },
          { key: "away", name: "Away", price: price(102, 2.02), is_best: true, line: 3.5 },
        ],
      },
    ],
    holds: [
      { sportsbook_key: "north", hold: 0.0355 },
      { sportsbook_key: "south", hold: 0.0298 },
    ],
    consensus: {
      books_used: 2,
      outcomes: [
        { key: "home", name: "Home", no_vig_probability: 0.5123 },
        { key: "away", name: "Away", no_vig_probability: 0.4877 },
      ],
    },
  } as unknown as OddsComparison;
}

const PROVENANCE = { as_of: "2026-03-14T19:30:00Z", inputs: {}, calls: [], fields: {} } as unknown as Provenance;

function scoped(child: ReactNode, provenance: Provenance | null) {
  return createElement(
    ExplainRoot,
    { enabled: true, open: provenance ? "1" : null, base: "/app/games/e1?market=spread" } as ComponentProps<typeof ExplainRoot>,
    createElement(
      ExplainScope,
      { carrier: "odds:e1:spread", source: provenance ? { kind: "record", provenance } : null } as ComponentProps<typeof ExplainScope>,
      child,
    ),
  );
}

function inScope(child: ReactNode, provenance: Provenance | null): string {
  return renderToStaticMarkup(scoped(child, provenance));
}

describe("the odds table with explanations on", () => {
  for (const [label, provenance] of [
    ["before explanation mode (links)", null],
    ["in explanation mode (buttons)", PROVENANCE],
  ] as const) {
    it(`explains every number it shows, ${label}`, () => {
      const html = inScope(createElement(OddsTable, { odds: odds() }), provenance);
      expect(unexplainedDigits(html)).toEqual([]);
      const ids = [...html.matchAll(/data-explain-id="([^"]+)"/g)].map((m) => m[1]);
      expect(ids).toContain("odds:e1:spread|holds[1].hold");
      expect(ids).toContain("odds:e1:spread|books[1].outcomes[0].line");
      expect(ids).toContain("odds:e1:spread|consensus.outcomes[1].no_vig_probability");
      expect(ids).toContain("odds:e1:spread|consensus.books_used");
      expect(new Set(ids).size).toBe(ids.length);
      if (provenance === null) {
        expect(html).toContain("explain=odds%3Ae1%3Aspread%7Cholds%5B1%5D.hold");
      } else {
        expect(html).toMatch(/<button[^>]*data-explain-id="odds:e1:spread\|holds\[1\]\.hold"/);
      }
    });
  }

  it("shows plain numbers while the flag is off", () => {
    const html = renderToStaticMarkup(createElement(OddsTable, { odds: odds() }));
    expect(html).not.toContain("data-explain-id");
    expect(html).toContain("<span>3.5%</span>");
  });
});

/** A synthetic profile document in the display mode given. */
function profile(displayMode: "standard" | "clear"): Profile {
  return {
    version: 1,
    updated_at: null,
    state: "unknown",
    books_held: [],
    odds_format: null,
    unit_size: null,
    display_mode: displayMode,
    quiet: { on: false, source: null, since: null, until: null },
    plan_mode: "off",
  } as Profile;
}

/** Renders the figures as the app shell does: inside the provider that holds the profile document. */
function inMode(mode: "standard" | "clear", child: ReactNode, provenance: Provenance | null): string {
  return renderToStaticMarkup(
    createElement(
      OddsFormatProvider,
      // The child goes in createElement's third argument, which the props type does not see.
      { cookie: undefined, flagOn: true, load: { state: "ready", profile: profile(mode) } } as Parameters<typeof OddsFormatProvider>[0],
      scoped(child, provenance),
    ),
  );
}

/** Each figure's accessible name, and the words it shows on screen (its text without the hidden `sr-only` part). */
function figureNames(html: string): { name: string; shows: string }[] {
  const words = (part: string) => part.replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
  return [...html.matchAll(/<(a|button)\b([^>]*\bdata-explain-id="[^"]*"[^>]*)>([\s\S]*?)<\/\1>/g)].map(([, , attributes, inner]) => {
    const label = attributes.match(/\baria-label="([^"]*)"/);
    return { name: label ? label[1] : words(inner), shows: words(inner.replace(/<span class="sr-only">[^<]*<\/span>/g, "")) };
  });
}

describe("the name of a figure in Clear Mode (F08)", () => {
  // The tracker's "Explain this line": a figure that shows no value of its own (its `text` is empty).
  const line = createElement(
    Explainable,
    // The child goes in createElement's third argument, which the props type does not see.
    { path: "timeline[*].cumulative_profit", shown: [1, 2], label: "Cumulative profit over time", text: "" } as ComponentProps<typeof Explainable>,
    "Explain this line",
  );

  for (const [form, provenance] of [
    ["a link", null],
    ["a button", PROVENANCE],
  ] as const) {
    it(`holds the words on screen of a figure with no value of its own, as ${form} (WCAG 2.5.3)`, () => {
      const html = inMode("clear", line, provenance);
      expect(html.startsWith(provenance ? "<button " : "<a ")).toBe(true);
      expect(html).not.toContain("aria-label=");
      expect(figureNames(html)).toEqual([{ name: "Cumulative profit over time: Explain this line", shows: "Explain this line" }]);
    });

    it(`is left as it was in standard mode, as ${form}`, () => {
      for (const html of [inMode("standard", line, provenance), inScope(line, provenance)]) {
        expect(html).toContain('aria-label="Cumulative profit over time: "');
        expect(html).not.toContain("sr-only");
      }
    });

    it(`holds the words on screen of every figure of the odds table, as ${form}`, () => {
      const names = figureNames(inMode("clear", createElement(OddsTable, { odds: odds() }), provenance));
      expect(names.length).toBeGreaterThan(10);
      for (const { name, shows } of names) {
        expect(shows).not.toBe("");
        expect(name.toLowerCase(), name).toContain(shows.toLowerCase());
      }
    });
  }
});

describe("the explanation dialog body", () => {
  const answer: Explanation = {
    path: "holds[0].hold",
    method: "odds.hold",
    version: 1,
    output: "hold",
    name: "Hold",
    summary: ["The share of all money a book keeps.", "It is how much the implied probabilities add up to above 100%."],
    formula: "hold = sum(1 / decimal) - 1",
    unrecorded: null,
    value: 0.035533,
    value_text: "0.035533",
    subjects: [{ path: "holds[*].sportsbook_key", value: "north" }],
    as_of: "2026-03-14T19:30:00Z",
    stored_at: null,
    steps: [],
    arguments: [],
    inputs: [
      {
        name: "prices",
        label: "Decimal prices",
        rows: [
          { label: "Home", value: "1.909091" },
          { label: "Away", value: "1.952381" },
        ],
        more: 2,
      },
    ],
    source_books: [{ key: "north", name: "North" }],
    record: null,
    data_mode: "synthetic",
  };

  it("shows the API's text, formula, inputs, data time and source books", () => {
    const html = renderToStaticMarkup(createElement(ExplanationBody, { answer, text: "3.6%" }));
    const text = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
    expect(text).toContain("The share of all money a book keeps.");
    expect(text).toContain("hold = sum(1 / decimal) - 1");
    expect(text).toContain("1.952381");
    expect(text).toContain("And 2 more.");
    expect(text).toContain("North");
    expect(text).toContain("odds.hold");
    expect(text).toContain("Shown as 3.6%");
    expect(text).toContain("Data as of 2026-03-14T19:30:00Z");
    expect(text).toContain("Synthetic data");
  });
});

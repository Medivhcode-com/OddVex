/**
 * Tap to Explain (F07), shared by the server pages and the client components: the
 * `?explain=` parameter, the ids of explainable figures, reading one plotted series, and the
 * messages for the API's refusals. No odds arithmetic: every number an explanation shows
 * comes from the API's answer (`POST /v1/explain`, `POST /v1/bets/explain`).
 */
import type { Schemas } from "@oddvex/types";
import { formatDateTime } from "./format";

export type Explanation = Schemas["ExplanationOut"];
export type Provenance = Schemas["ProvenanceOut"];
export type WhyRule = Schemas["WhyRuleOut"];

/** Where a figure's explanation comes from: the provenance the screen holds, or the tracker. */
export type ExplainSource =
  | { kind: "record"; provenance: Provenance }
  | { kind: "bet"; betId: string }
  | { kind: "summary" }
  | { kind: "analytics" }
  | { kind: "tag_results" };

/** The accessible hint of every explainable figure. */
export const EXPLAIN_HINT = "Shows how this figure is worked out";

const PARAM = /^[A-Za-z0-9_.:|/[\]*-]{1,300}$/;

/**
 * The `explain` search parameter: `null` when absent (explanation mode off), the figure id
 * when it is a valid one, and `"1"` (mode on, nothing to open) for anything else.
 */
export function readExplainParam(value: string | string[] | undefined | null): string | null {
  if (value === undefined || value === null) return null;
  const one = Array.isArray(value) ? value[0] : value;
  if (one === undefined) return null;
  return PARAM.test(one) ? one : "1";
}

/** The id of one figure: its carrier's stable identity and the figure's path. */
export function explainId(carrier: string, path: string): string {
  return `${carrier}|${path}`;
}

/** The carrier id of an object embedded in another (an event inside an odds answer). */
export function embedded(parent: string, child: string): string {
  return `${parent}/${child}`;
}

/** `base` (a path with its query) with `explain` set to `id`, or removed when `id` is null. */
export function explainHref(base: string, id: string | null): string {
  const url = new URL(base, "http://web.invalid");
  if (id === null) url.searchParams.delete("explain");
  else url.searchParams.set("explain", id);
  const query = url.searchParams.toString();
  return query ? `${url.pathname}?${query}` : url.pathname;
}

/**
 * The value at `path` of `body`, P0.2's way: `a.b[2].c`, with at most one `[*]` (the last list
 * level), which keeps the whole list there and reads the rest of the path in each item:
 * `series[1].points[*].price` is one plotted series of prices. `undefined` when absent.
 */
export function valuesAt(body: unknown, path: string): unknown {
  const tokens: (string | number | "*")[] = [];
  for (const part of path.split(".")) {
    const match = /^([A-Za-z_][A-Za-z0-9_]*)((?:\[(?:\d+|\*)\])*)$/.exec(part);
    if (!match) return undefined;
    tokens.push(match[1]);
    for (const index of match[2].match(/\[(\d+|\*)\]/g) ?? []) {
      const inner = index.slice(1, -1);
      tokens.push(inner === "*" ? "*" : Number(inner));
    }
  }
  return walk(body, tokens);
}

/** One token at a time; a `*` keeps the whole list and reads the rest of the path in each item (null stays null). */
function walk(node: unknown, tokens: readonly (string | number | "*")[]): unknown {
  if (tokens.length === 0) return node;
  const [head, ...rest] = tokens;
  if (head === "*") {
    if (!Array.isArray(node)) return undefined;
    return node.map((item) => (item === null || item === undefined ? null : walk(item, rest)));
  }
  if (typeof head === "number") {
    if (!Array.isArray(node)) return undefined;
    return walk(node[head], rest);
  }
  if (node === null || typeof node !== "object" || Array.isArray(node)) return undefined;
  return walk((node as Record<string, unknown>)[head], rest);
}

/** The message shown for a refused explanation. */
export function explainErrorMessage(status: number, code: string, message: string): string {
  if (code === "explanation_mismatch") return "This figure has changed. Refresh to see the current figure.";
  if (code === "unverified_provenance") return "This figure's record could not be checked. Refresh the screen to explain it.";
  if (status === 413) return "This chart holds too much data to explain here.";
  if (status === 429) return "Too many requests; try again in a moment.";
  if (status === 0) return "You appear to be offline. Check your connection and try again.";
  return message;
}

/** Banner text while explanation mode is on, with the data time written for people. */
export function bannerText(asOf: string | null): string {
  return asOf
    ? `Explanations are on. Figures as of ${formatDateTime(asOf)}; live updates are paused.`
    : "Explanations are on. Live updates are paused.";
}

/**
 * Said in explanation mode when no figure on the page has the id in `?explain=`. The screen read
 * its data again with provenance, and the figure the reader followed is not in that answer: a
 * price moved or went stale, or a row no longer qualifies.
 */
export const FIGURE_GONE = "That figure is no longer on this screen.";

/**
 * Whether the figure named in `?explain=` was on the page when it opened. Each figure with that
 * id adds itself while it is mounted. The page's root settles once everything inside it has
 * mounted (React runs effects children first), and `missing()` is true when no figure had added
 * itself by then. So the server and the first render in the browser never say a figure is
 * missing. A figure that mounts later takes the notice away; one that leaves later (the reader
 * switched the odds format, say) does not bring it back: the notice answers the link followed.
 */
export type FigurePresence = {
  /** A figure with the id has mounted; the function returned removes it again. */
  add: () => () => void;
  /** Everything inside the root has mounted. */
  settle: () => void;
  subscribe: (listener: () => void) => () => void;
  missing: () => boolean;
};

export function figurePresence(): FigurePresence {
  let present = 0;
  let settled = false;
  let gone = false;
  const listeners = new Set<() => void>();
  const changed = () => {
    for (const listener of listeners) listener();
  };
  return {
    add: () => {
      present += 1;
      if (gone) {
        gone = false;
        changed();
      }
      let removed = false;
      return () => {
        if (removed) return;
        removed = true;
        present -= 1;
      };
    },
    settle: () => {
      if (settled) return;
      settled = true;
      gone = present === 0;
      if (gone) changed();
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    missing: () => gone,
  };
}

/**
 * The banner's data time for a screen of several records (one board per game, one record
 * per row): the earliest of their `as_of`, so every figure on the screen is at least as
 * recent as the time shown. Null when none has one.
 */
export function earliestAsOf(times: readonly (string | null | undefined)[]): string | null {
  let earliest: string | null = null;
  for (const time of times) {
    if (!time || Number.isNaN(Date.parse(time))) continue;
    if (earliest === null || Date.parse(time) < Date.parse(earliest)) earliest = time;
  }
  return earliest;
}

/**
 * For the coverage tests: every run of digits in the visible text of `html` that is not
 * inside an explainable figure (`data-explain-id`), an exempt figure (`data-explain-exempt`),
 * a `<time>` or a chart axis (`data-chart-axis`). Empty when every number on the page is
 * explained or marked with its reason. Character references (`&#x27;` for an apostrophe)
 * are markup, not numbers on the screen, so they are removed first.
 */
export function unexplainedDigits(html: string): string[] {
  const stripped = html
    .replace(/<script[\s\S]*?<\/script>/g, " ")
    .replace(/<style[\s\S]*?<\/style>/g, " ")
    .replace(/&#(x[0-9a-fA-F]+|[0-9]+);/g, "'");
  const found: string[] = [];
  const stack: boolean[] = [];
  const tag = /<(\/?)([a-zA-Z][a-zA-Z0-9-]*)([^>]*?)(\/?)>|([^<]+)/g;
  const VOID = new Set(["br", "img", "input", "meta", "link", "hr", "wbr", "source", "area", "col", "embed", "track"]);
  let match: RegExpExecArray | null;
  while ((match = tag.exec(stripped)) !== null) {
    const [, closing, name, attributes, selfClosing, text] = match;
    if (text !== undefined) {
      if (stack.includes(true)) continue;
      for (const digits of text.match(/\d+/g) ?? []) found.push(digits);
      continue;
    }
    const lower = name.toLowerCase();
    if (closing) {
      stack.pop();
      continue;
    }
    if (selfClosing || VOID.has(lower)) continue;
    stack.push(
      lower === "time" ||
        lower === "title" ||
        /\sdata-explain-(id|exempt)=/.test(attributes) ||
        /\sdata-chart-axis/.test(attributes),
    );
  }
  return found;
}

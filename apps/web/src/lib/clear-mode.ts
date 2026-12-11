/**
 * F08 Clear Mode: the words a row's spoken update is made of. Pure: every number is an API field printed with the
 * existing formatters (`formatPrice`, `formatSignedPercent`); a line is the text the page already shows. No odds math,
 * and no client-time text (no age, no countdown, nothing read from the clock): a summary changes only when the API's
 * data or the chosen odds format changes, so a focused row is not re-announced by a ticking "Updated 42s ago".
 */
import { formatPrice, formatSignedPercent, type OddsFormat } from "@/lib/format";

export const CLEAR_MODE_FLAG = "clear_mode";
export const CLEAR_MODE_FEATURE = "clear_mode";
/** The label of the best price in Clear Mode, where "Best" alone is spelled out. */
export const BEST_PRICE_LABEL = "Best price";
export const CLEAR_MODE_LABEL = "Clear Mode";
/** Names the screens that speak updates (the odds board, the game page's table and the value screen), and only those. */
export const CLEAR_MODE_NOTE =
  "Higher contrast, best and stale prices spelled out, and spoken updates for the focused row on the odds, game and value screens, at most every 10 seconds.";
export const CLEAR_MODE_NOT_AVAILABLE = "Clear Mode is not available right now.";

/**
 * Whether Settings shows the Clear Mode switch. `offered` is the page's answer for turning it on (the server lists
 * `clear` in the options and `mayUse` says yes). While the profile is in Clear Mode the switch is always shown, so the
 * user can leave it even when the entitlements or the options could not be read (`ProfileSettingsForm` asks this
 * before it needs the options): the server answers `clear` only while it is
 * available, so this copies no rule.
 */
export function showClearModeSwitch(offered: boolean, displayMode: string | null | undefined): boolean {
  return offered || displayMode === "clear";
}

export type SummaryPrice = { american: number; decimal: number; implied_probability: number };

/** A sportsbook row of the game page's odds table. `status` is the book's market status; only `open` lists prices. */
export type BookRowParts = {
  kind: "book";
  book: string;
  status: string;
  stale: boolean;
  outcomes: { name: string; line: string | null; price: SummaryPrice; best: boolean }[];
};
/** An event card of the odds board: the best price of each outcome and the book that has it. */
export type BoardCardParts = {
  kind: "board";
  event: string;
  outcomes: { name: string; line: string | null; price: SummaryPrice; book: string }[];
};
/** A value row (table row or phone card). `edge` is the API's edge, a fraction. */
export type ValueRowParts = {
  kind: "value";
  event: string;
  outcome: string;
  line: string | null;
  book: string;
  price: SummaryPrice;
  edge: number;
};
export type RowParts = BookRowParts | BoardCardParts | ValueRowParts;

function named(name: string, line: string | null): string {
  return line ? `${name} ${line}` : name;
}

/** The text a focused row's update says, after "Updated: ". */
export function rowSummary(parts: RowParts, format: OddsFormat): string {
  switch (parts.kind) {
    case "book": {
      if (parts.status !== "open") return `${parts.book}: ${parts.status}.`;
      const prices = parts.outcomes.map((o) => `${named(o.name, o.line)} ${formatPrice(o.price, format)}${o.best ? ", best price" : ""}`);
      return `${parts.book}: ${prices.join("; ")}${parts.stale ? "; stale" : ""}.`;
    }
    case "board": {
      const prices = parts.outcomes.map((o) => `${named(o.name, o.line)} best price ${formatPrice(o.price, format)} at ${o.book}`);
      return `${parts.event}: ${prices.join("; ")}.`;
    }
    case "value":
      return `${parts.event}: ${named(parts.outcome, parts.line)}, best price ${formatPrice(parts.price, format)} at ${parts.book}, edge ${formatSignedPercent(parts.edge, 2)}.`;
  }
}

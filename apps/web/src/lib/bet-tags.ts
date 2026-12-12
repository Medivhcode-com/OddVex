/**
 * Bet tags (F15) on the web: the tracker's request rule and the sentences of "Results by
 * tag". Pure, so they are tested without a server (`bet-tags.test.ts`, `tag-results.test.ts`).
 * Every number shown comes from the API's answer; nothing here computes one.
 */
import type { BetCsvImport, TagResultRow } from "@/lib/types";

type Query = Record<string, string | number | boolean | undefined>;

/**
 * The query of the tracker's `/v1/bets` reads. While `bet_tags` is off it is `base` exactly
 * (the request of the release before); while on it adds `include_tags` and, when a tag is
 * picked, `tag`.
 */
export function betsQuery(base: Query, tagsOn: boolean, tag?: string | null): Query {
  if (!tagsOn) return base;
  return tag ? { ...base, include_tags: true, tag } : { ...base, include_tags: true };
}

/** The `tag` search parameter: an id the API could have issued, or null. */
export function readTagParam(value: string | string[] | undefined): string | null {
  const one = Array.isArray(value) ? value[0] : value;
  return one && /^[A-Za-z0-9_-]{1,32}$/.test(one) ? one : null;
}

/** A bet's tag names in the order the API sent its ids (tag name order). */
export function tagNames(tagIds: readonly string[] | null | undefined, tags: readonly { id: string; name: string }[]): string[] {
  const byId = new Map(tags.map((tag) => [tag.id, tag.name]));
  return (tagIds ?? []).flatMap((id) => (byId.has(id) ? [byId.get(id) as string] : []));
}

/** One-tap suggestions on the tags page: they only fill the name field. */
export const SUGGESTIONS = ["Own model", "Creator", "Boost", "Hunch"] as const;

export const PRIVACY_NOTE = "Tags are private labels for your own records. Nobody else sees them.";

/** In place of the results by tag when they could not be read; the rest of the page stays. */
export const RESULTS_FAILED = "Couldn't load results by tag.";
export const NO_SPREAD = "These bets all returned the same share of their stake, so there is no range to show.";

/** The ROI cell below the line: `counted` (settled, not void, with an amount), as the results note says, not `settled`. */
export function notEnoughData(row: Pick<TagResultRow, "counted">, minimum: number): string {
  return `Not enough data (${row.counted} of ${minimum} settled bets that count)`;
}

export function roiCount(counted: number): string {
  return `ROI over ${counted} ${counted === 1 ? "bet" : "bets"}`;
}

export function clvCount(sample: number): string {
  return `Average CLV, ${sample} ${sample === 1 ? "bet" : "bets"} with a closing price`;
}

export function unpricedText(unpriced: number): string {
  return unpriced === 1 ? "1 bet has no recorded amount" : `${unpriced} bets have no recorded amount`;
}

/** The API's tallies of a CSV import (`BetCsvImportOut`), summed over the parts sent. */
export type ImportTally = Pick<BetCsvImport, "imported" | "duplicates" | "tags_linked_to_duplicates" | "tags_skipped_full">;

/** The result line of a CSV import, from the API's tallies. */
export function importSummary(tally: ImportTally): string {
  const { imported, duplicates, tags_linked_to_duplicates: added, tags_skipped_full: skipped } = tally;
  const bets = `Imported ${imported} ${imported === 1 ? "bet" : "bets"}`;
  let text = duplicates ? `${bets}, skipped ${duplicates} already here` : bets;
  if (added) text += `. Added ${added} ${added === 1 ? "tag" : "tags"} to bets already here`;
  if (skipped) {
    text += skipped === 1
      ? ". 1 tag not added to a bet that already carries the most tags allowed"
      : `. ${skipped} tags not added to bets that already carry the most tags allowed`;
  }
  return text;
}

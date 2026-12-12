/**
 * Bet tags (F15) on mobile: the sentences of "Results by tag" and the tag helpers, the same words as the web app.
 * Pure. Every number shown comes from the API's answer; nothing here computes one.
 */
import type { BetTagQuery } from '@/api/client';
import type { BetTag, BetTagConditions, BetTagRule, TagResultRow } from '@/api/types';

/** One-tap suggestions on the tags screen: they only fill the name field ("Creator" leaves room for a name). */
export const SUGGESTIONS = ['Own model', 'Creator', 'Boost', 'Hunch'] as const;

export function suggestionText(suggestion: (typeof SUGGESTIONS)[number]): string {
  return suggestion === 'Creator' ? 'Creator: ' : suggestion;
}

export const PRIVACY_NOTE = 'Tags are private labels for your own records. Nobody else sees them.';

/** Shown in place of the results when their read fails; the rest of the screen stays. */
export const RESULTS_FAILED = "Couldn't load results by tag.";

export const NO_SPREAD = 'These bets all returned the same share of their stake, so there is no range to show.';

/** The ROI cell below the line: `counted` (settled, not void, with an amount), as the results note says, not `settled`. */
export function notEnoughData(row: Pick<TagResultRow, 'counted'>, minimum: number): string {
  return `Not enough data (${row.counted} of ${minimum} settled bets that count)`;
}

export function roiCount(counted: number): string {
  return `ROI over ${counted} ${counted === 1 ? 'bet' : 'bets'}`;
}

export function clvCount(sample: number): string {
  return `Average CLV, ${sample} ${sample === 1 ? 'bet' : 'bets'} with a closing price`;
}

/** The CLV cell when there is no average to show. */
export function clvMissing(sample: number): string {
  return sample === 0 ? 'No closing prices recorded' : `Not enough data (${sample} with a closing price)`;
}

export function unpricedText(unpriced: number): string {
  return unpriced === 1 ? '1 bet has no recorded amount' : `${unpriced} bets have no recorded amount`;
}

/** A bet's tag names in the order the API sent its ids (tag name order); ids of deleted tags are dropped. */
export function tagNames(tagIds: readonly string[] | null | undefined, tags: readonly Pick<BetTag, 'id' | 'name'>[]): string[] {
  const byId = new Map(tags.map((tag) => [tag.id, tag.name]));
  return (tagIds ?? []).flatMap((tagId) => {
    const name = byId.get(tagId);
    return name === undefined ? [] : [name];
  });
}

const CONDITION_LABELS: Record<string, string> = {
  sportsbook: 'Sportsbook',
  sport: 'Sport',
  bet_type: 'Bet type',
  market: 'Market',
  source: 'Source',
};

/** "Sportsbook is Summit and Bet type is parlay": the rule's conditions that are set, in the API's order. */
export function ruleText(rule: Pick<BetTagRule, 'conditions'>): string {
  return Object.entries(rule.conditions)
    .filter(([, value]) => value !== null && value !== undefined)
    .map(([key, value]) => `${CONDITION_LABELS[key] ?? key} is ${String(value)}`)
    .join(' and ');
}

/** The conditions to send: blank text fields left out, the rest trimmed. */
export function ruleConditions(fields: {
  sportsbook: string;
  sport: string;
  market: string;
  bet_type: BetTagConditions['bet_type'] | '';
  source: BetTagConditions['source'] | '';
}): BetTagConditions {
  const conditions: BetTagConditions = {};
  if (fields.sportsbook.trim()) conditions.sportsbook = fields.sportsbook.trim();
  if (fields.sport.trim()) conditions.sport = fields.sport.trim();
  if (fields.market.trim()) conditions.market = fields.market.trim();
  if (fields.bet_type) conditions.bet_type = fields.bet_type;
  if (fields.source) conditions.source = fields.source;
  return conditions;
}

export function taggedCount(count: number): string {
  return `Tagged ${count} ${count === 1 ? 'bet' : 'bets'}.`;
}

/**
 * F15's part of the tracker's `/v1/bets` reads: nothing while bet tags are off (the request of the release before),
 * `include_tags` while on, and `tag` when one is picked.
 */
export function betTagQuery(tagsOn: boolean, tag: string | null): BetTagQuery {
  if (!tagsOn) return {};
  return tag ? { include_tags: true, tag } : { include_tags: true };
}

/** A cache-key suffix for that query: empty while off, so the keys stay those of the release before. */
export function betTagKey(query: BetTagQuery): string {
  if (!query.include_tags) return '';
  return query.tag ? `:tags:${query.tag}` : ':tags';
}

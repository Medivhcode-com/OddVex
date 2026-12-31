/**
 * Tap to Explain (F07): the API calls and the small helpers the explain components share. No odds arithmetic:
 * every number an explanation shows comes from the API's answer (`POST /v1/explain`, `POST /v1/bets/explain`).
 * The same rules as the web app's `src/lib/explain.ts`.
 */
import type { Schemas } from '@oddvex/types';

import { apiRequest, ApiError, ApiUnavailableError } from '@/api/client';
import { formatStart } from '@/utils/format';

export type Explanation = Schemas['ExplanationOut'];
export type Provenance = Schemas['ProvenanceOut'];
export type WhyRule = Schemas['WhyRuleOut'];

/** Where a figure's explanation comes from. */
export type ExplainSource =
  | { kind: 'record'; provenance: Provenance }
  | { kind: 'bet'; betId: string }
  | { kind: 'summary' }
  | { kind: 'analytics' }
  /** Results by tag (F15): `GET /v1/bet-tags/results`, explained from the account. */
  | { kind: 'tag_results' }
  /** A calculator answer: the same request sent again with `provenance=true`. */
  | { kind: 'calc'; endpoint: string; body: unknown };

/** The accessibility hint of every explainable figure. */
export const EXPLAIN_HINT = 'Shows how this figure is worked out';

/** The id of one figure: its carrier's stable identity and the figure's path. */
export function explainId(carrier: string, path: string): string {
  return `${carrier}|${path}`;
}

/**
 * The value at `path` of `body`, P0.2's way: `a.b[2].c`, with at most one `[*]` (the last list level), which keeps
 * the whole list there and reads the rest of the path in each item: `game_log[*].value` is one plotted series of
 * values. `undefined` when absent.
 */
export function valuesAt(body: unknown, path: string): unknown {
  const tokens: (string | number | '*')[] = [];
  for (const part of path.split('.')) {
    const match = /^([A-Za-z_][A-Za-z0-9_]*)((?:\[(?:\d+|\*)\])*)$/.exec(part);
    if (!match) return undefined;
    tokens.push(match[1]);
    for (const index of match[2].match(/\[(\d+|\*)\]/g) ?? []) {
      const inner = index.slice(1, -1);
      tokens.push(inner === '*' ? '*' : Number(inner));
    }
  }
  return walk(body, tokens);
}

/** One token at a time; a `*` keeps the whole list and reads the rest of the path in each item (null stays null). */
function walk(node: unknown, tokens: readonly (string | number | '*')[]): unknown {
  if (tokens.length === 0) return node;
  const [head, ...rest] = tokens;
  if (head === '*') {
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

/** Explains one figure from the source the screen holds. */
export async function fetchExplanation(source: ExplainSource, path: string, shown: unknown): Promise<Explanation> {
  if (source.kind === 'record') {
    return apiRequest<Explanation>('/v1/explain', {
      body: { provenance: source.provenance, path, shown },
    });
  }
  if (source.kind === 'calc') {
    const answer = await apiRequest<{ provenance?: Provenance | null }>(source.endpoint, {
      body: source.body,
      query: { provenance: true },
    });
    if (!answer.provenance) throw new ApiError(422, 'no_provenance', 'This figure has no record to explain.');
    return apiRequest<Explanation>('/v1/explain', {
      body: { provenance: answer.provenance, path, shown },
    });
  }
  const body =
    source.kind === 'bet' ? { source: 'bet', bet_id: source.betId, path, shown } : { source: source.kind, path, shown };
  return apiRequest<Explanation>('/v1/bets/explain', {
    auth: 'required',
    body,
  });
}

let whyCatalog: Promise<Map<string, WhyRule>> | null = null;

/** The reviewed "why is this here" rules, loaded once per app session on first use. */
export function loadWhyRules(): Promise<Map<string, WhyRule>> {
  whyCatalog ??= apiRequest<{ rules: WhyRule[] }>('/v1/explain/why').then(
    (found) => new Map(found.rules.map((rule) => [rule.key, rule])),
    () => {
      whyCatalog = null;
      return new Map<string, WhyRule>();
    },
  );
  return whyCatalog;
}

/** For tests: forget the loaded catalog. */
export function resetWhyRules(): void {
  whyCatalog = null;
}

/** The message shown for a refused explanation. */
export function explainErrorMessage(error: unknown): string {
  if (error instanceof ApiUnavailableError) return 'You appear to be offline. Check your connection and try again.';
  if (!(error instanceof ApiError)) return 'Something went wrong. Try again.';
  if (error.code === 'explanation_mismatch') return 'This figure has changed. Refresh to see the current figure.';
  if (error.code === 'unverified_provenance')
    return "This figure's record could not be checked. Refresh the screen to explain it.";
  if (error.status === 413) return 'This chart holds too much data to explain here.';
  if (error.status === 429) return 'Too many requests; try again in a moment.';
  return error.message;
}

/** Banner text while explanation mode is on, with the data time written for people (device time zone). */
export function bannerText(asOf: string | null | undefined, timeZone?: string): string {
  return asOf && !Number.isNaN(Date.parse(asOf))
    ? `Explanations are on. Figures as of ${formatStart(asOf, timeZone)}; live updates are paused.`
    : 'Explanations are on. Live updates are paused.';
}

/**
 * The banner's data time for a screen of several records (one per row): the earliest of their `as_of`, so every
 * figure on the screen is at least as recent as the time shown. Null when none has one.
 */
export function earliestAsOf(times: readonly (string | null | undefined)[]): string | null {
  let earliest: string | null = null;
  for (const time of times) {
    if (!time || Number.isNaN(Date.parse(time))) continue;
    if (earliest === null || Date.parse(time) < Date.parse(earliest)) earliest = time;
  }
  return earliest;
}

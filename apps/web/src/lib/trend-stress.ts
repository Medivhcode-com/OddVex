/**
 * The trend stress test (F10): the analyzer's query and the words for the API's `trend_stress` member.
 *
 * Nothing is computed here. Every number, both flags and the verdict come from the API's
 * `prop.trend_stress` method; this file only maps them to text. An unknown verdict renders nothing.
 */
import type { Schemas } from "@oddvex/types";
import { formatPercent, formatPoints } from "@/lib/format";

export type TrendStress = Schemas["TrendStressOut"];
export type TrendVerdict = TrendStress["verdict"];

/** The summary line for each verdict the API can send. The client chooses none of them. */
export const TREND_VERDICT_SUMMARY: Record<TrendVerdict, string> = {
  no_games: "Not enough games to test",
  fragile_both: "Fragile: dropping one game or leaving out overtime games changes this",
  fragile_loo: "Fragile: dropping one game changes this",
  fragile_ot: "Fragile: leaving out overtime games changes this",
  holds_ot_unknown: "No single game changes this; overtime cannot be checked",
  holds: "Holds up: no single game or overtime changes this",
};

/**
 * The analyzer's query. `trend_stress=true` is added only while the `trend_stress` flag is on; with the flag off or
 * missing the query is exactly the one sent before this feature.
 */
export function analyzerQuery(
  filters: { market?: string; window: string; split: string },
  flags: Record<string, boolean>,
): Record<string, string | undefined> {
  const query: Record<string, string | undefined> = { market: filters.market, window: filters.window, split: filters.split };
  if (flags.trend_stress === true) query.trend_stress = "true";
  return query;
}

export type TrendRow = { label: string; over: number; games: number; rate: string };

export type TrendStressText = {
  summary: string;
  rows: TrendRow[];
  lines: string[];
  rule: string;
  footer: string;
};

const sample = (s: { over_count: number; sample_size: number; rate?: number | null }) => `${s.over_count} of ${s.sample_size}`;

/**
 * Everything the disclosure says, from the member as served. `asOf` is the member's `as_of`, already formatted.
 * Returns null for a verdict this client does not know, so nothing is shown rather than something wrong.
 */
export function trendStressText(stress: TrendStress, asOf: string): TrendStressText | null {
  const summary = Object.prototype.hasOwnProperty.call(TREND_VERDICT_SUMMARY, stress.verdict) ? TREND_VERDICT_SUMMARY[stress.verdict] : undefined;
  if (summary === undefined) return null;
  const { recent, baseline, leave_one_out: loo, overtime } = stress;
  const rows: TrendRow[] = [
    { label: "Recent", over: recent.over_count, games: recent.sample_size, rate: formatPercent(recent.rate) },
    { label: "All logged games", over: baseline.over_count, games: baseline.sample_size, rate: formatPercent(baseline.rate) },
  ];
  if (overtime.reported && overtime.recent && overtime.baseline) {
    rows.push(
      { label: "Recent without overtime games", over: overtime.recent.over_count, games: overtime.recent.sample_size, rate: formatPercent(overtime.recent.rate) },
      { label: "All logged games without overtime games", over: overtime.baseline.over_count, games: overtime.baseline.sample_size, rate: formatPercent(overtime.baseline.rate) },
    );
  }

  const range =
    baseline.ci_low === null || baseline.ci_low === undefined || baseline.ci_high === null || baseline.ci_high === undefined
      ? ""
      : `, 95% range ${formatPercent(baseline.ci_low)} to ${formatPercent(baseline.ci_high)}`;
  const lines = [
    `Recent: ${sample(recent)} over (${formatPercent(recent.rate)}). All logged games: ${sample(baseline)} (${formatPercent(baseline.rate)}${range}). ${stress.shared_games} ${stress.shared_games === 1 ? "game is" : "games are"} in both.`,
  ];
  if (stress.same_games) lines.push("Recent window and all logged games are the same games.");
  if (recent.sample_size > 0) {
    if (loo.rate_low === null || loo.rate_low === undefined || loo.rate_high === null || loo.rate_high === undefined) {
      lines.push("Only one game is counted; dropping it leaves nothing to compare.");
    } else {
      let text = `With any one of the ${recent.sample_size} recent games dropped (one game fewer), the recent rate is ${formatPercent(loo.rate_low)} to ${formatPercent(loo.rate_high)}.`;
      if (loo.baseline_rate_low !== null && loo.baseline_rate_low !== undefined && loo.baseline_rate_high !== null && loo.baseline_rate_high !== undefined) {
        text += ` With any one of all ${baseline.sample_size} logged games dropped, the rate of all logged games is ${formatPercent(loo.baseline_rate_low)} to ${formatPercent(loo.baseline_rate_high)}.`;
      }
      lines.push(text);
    }
  }
  if (!overtime.reported) {
    lines.push(`Overtime is not reported for ${overtime.unknown_games} of these games, so this check cannot be made.`);
  } else if (overtime.recent && overtime.baseline) {
    lines.push(
      `Without ${overtime.recent_games ?? 0} overtime ${overtime.recent_games === 1 ? "game" : "games"}, recent: ${sample(overtime.recent)} (${formatPercent(overtime.recent.rate)}). Without ${overtime.baseline_games ?? 0} overtime ${overtime.baseline_games === 1 ? "game" : "games"}, all logged games: ${sample(overtime.baseline)} (${formatPercent(overtime.baseline.rate)}).`,
    );
  }
  return {
    summary,
    rows,
    lines,
    rule: `A change counts when the recent rate moves ${formatPoints(stress.material_change)} or more, or no longer sits on the same side of the rate of all logged games.`,
    footer: `As of ${asOf}. Past games only; this is not a prediction.`,
  };
}

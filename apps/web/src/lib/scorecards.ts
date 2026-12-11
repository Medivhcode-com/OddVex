/**
 * Wording for the open scorecard pages (F12). Formatting only: every number comes from the API
 * (`scorecard.series_summary` and the stored `scorecard.value_flag` records), so nothing here
 * computes odds, probabilities or intervals.
 */
import { formatPercent, formatSignedPercent } from "@/lib/format";

/**
 * A scorecard time with its year: "Nov 16, 2026, 2:14 PM EST". Records and series stay public for years, so a time without
 * its year would be ambiguous.
 */
export function formatScorecardTime(iso: string, timeZone = "America/New_York"): string {
  return new Intl.DateTimeFormat("en-US", { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone, timeZoneName: "short" }).format(
    new Date(iso),
  );
}

/** A figure as the API sends it: its value and interval, or nulls when it is withheld. */
export type Figure = { sample_size: number; games: number; value: number | null; ci_low: number | null; ci_high: number | null };

export type FigureKind = "signed" | "rate";

function percent(value: number, kind: FigureKind, digits: number): string {
  return kind === "signed" ? formatSignedPercent(value, digits) : formatPercent(value, digits);
}

/** "n = 33 in 30 games": the records and distinct games a figure is computed over. */
export function sampleText(sampleSize: number, games: number): string {
  return `n = ${sampleSize} in ${games} ${games === 1 ? "game" : "games"}`;
}

/** Whether the API withheld the figure (too few records or games). */
export function isWithheld(figure: Figure): boolean {
  return figure.value === null;
}

/**
 * The value of a figure as text: "+0.42%", or "Not enough data" when it is withheld.
 * `digits` is the number of decimals of the percentage.
 */
export function figureValue(figure: Figure, kind: FigureKind, digits = 2): string {
  return figure.value === null ? "Not enough data" : percent(figure.value, kind, digits);
}

/**
 * The line under a figure: "n = 33 in 30 games; 95% interval −0.30% to +1.14%", or, when it is
 * withheld, "n = 12 in 9 games; 30 records in 30 games needed".
 */
export function figureDetail(figure: Figure, kind: FigureKind, need: { records: number; games: number }, level = 0.95, digits = 2): string {
  const sample = sampleText(figure.sample_size, figure.games);
  if (figure.value === null || figure.ci_low === null || figure.ci_high === null) {
    return `${sample}; ${need.records} records in ${need.games} games needed`;
  }
  const interval = `${Math.round(level * 100)}% interval ${percent(figure.ci_low, kind, digits)} to ${percent(figure.ci_high, kind, digits)}`;
  return `${sample}; ${interval}`;
}

/** A calibration bin's range of consensus probabilities, as "40% to 60%". */
export function binLabel(low: number, high: number): string {
  return `${formatPercent(low, 0)} to ${formatPercent(high, 0)}`;
}

const REASONS: Record<string, string> = {
  no_closing_capture: "No capture close enough to the start",
  line_not_quoted_at_close: "The line was not quoted at the close",
  too_few_books_at_close: "Fewer than 2 books quoted it at the close",
};

/** Why a record has no comparison with the closing line, in words. */
export function closingReasonText(reason: string | null | undefined): string {
  if (!reason) return "";
  return REASONS[reason] ?? "No closing line";
}

/** "Yes", "No", or "Not compared": whether a record beat the closing line, in words. */
export function beatCloseText(beat: boolean | null | undefined): string {
  if (beat === true) return "Yes";
  if (beat === false) return "No";
  return "Not compared";
}

/** A record's result in words. */
export function resultText(result: string | null | undefined): string {
  if (result === "won") return "Won";
  if (result === "lost") return "Lost";
  if (result === "push") return "Push";
  return "No result";
}

/** "Series 2 (current)" or "Series 1 (closed)", with the versions it was recorded under. */
export function seriesLabel(series: { id: number; current: boolean }): string {
  return `Series ${series.id} (${series.current ? "current" : "closed"})`;
}

export function versionsText(series: { signal_method: string; signal_version: number; scoring_method: string; scoring_version: number; rules_version: number }): string {
  return `${series.signal_method} version ${series.signal_version}, ${series.scoring_method} version ${series.scoring_version}, builder rules version ${series.rules_version}`;
}

/** The series a signal page shows: the one asked for, else the current one, else the newest. */
export function pickSeries<T extends { id: number; current: boolean }>(series: readonly T[], requested: string | undefined): T | undefined {
  if (requested !== undefined && /^\d+$/.test(requested)) {
    const found = series.find((s) => s.id === Number(requested));
    if (found) return found;
  }
  return series.find((s) => s.current) ?? series[series.length - 1];
}

/** A positive whole-number id from a query string, or undefined. */
export function cursorParam(value: string | undefined): number | undefined {
  if (value === undefined || !/^[1-9]\d{0,17}$/.test(value)) return undefined;
  return Number(value);
}

/** What the pages say when the API answers 403 `plan_required`. */
export const PLAN_REQUIRED_TEXT = "Open scorecards are not included in your plan.";
/** What the pages say for a viewer in Quiet Mode (the API withheld figures and records). */
export const QUIET_TEXT = "Quiet Mode is on, so scorecard figures and records are not shown. The method and its limits are below.";

/** Pure display helpers. No odds math lives here: prices arrive from the API already converted. */

/** `implied_probability` is offered only while the `profile_settings` flag is on. */
export type OddsFormat = "american" | "decimal" | "implied_probability";

export function formatAmerican(value: number): string {
  const rounded = Math.round(value);
  return rounded > 0 ? `+${rounded}` : `${rounded}`.replace("-", "−");
}

export function formatDecimal(value: number): string {
  return value.toFixed(2);
}

/**
 * Prints the field of the API's price that matches the format. Nothing is converted here: implied probability is
 * the API's own `implied_probability` (1 divided by the decimal price, computed in quant/odds.py).
 */
export function formatPrice(price: { american: number; decimal: number; implied_probability: number }, format: OddsFormat): string {
  if (format === "implied_probability") return formatPercent(price.implied_probability);
  return format === "american" ? formatAmerican(price.american) : formatDecimal(price.decimal);
}

/**
 * The small line under a price in the odds tables: "Best" for the best price, otherwise the implied probability. Empty
 * when the price itself is already printed as the implied probability, so the same percentage is not shown twice.
 */
export function priceNote(price: { implied_probability: number }, format: OddsFormat, best: boolean): string {
  if (best) return "Best";
  return format === "implied_probability" ? "" : formatPercent(price.implied_probability);
}

export function formatLine(line: number | null | undefined, opts: { signed?: boolean } = {}): string {
  if (line === null || line === undefined) return "";
  const abs = Number.isInteger(line) ? `${Math.abs(line)}` : Math.abs(line).toFixed(1);
  if (!opts.signed) return line < 0 ? `−${abs}` : abs;
  if (line === 0) return "PK";
  return line > 0 ? `+${abs}` : `−${abs}`;
}

export function formatPercent(probability: number | null | undefined, digits = 1): string {
  if (probability === null || probability === undefined || Number.isNaN(probability)) return "n/a";
  const text = Math.abs(probability * 100).toFixed(digits);
  // A true minus sign, and never a "-0.0%".
  return `${probability < 0 && Number(text) !== 0 ? "−" : ""}${text}%`;
}

/**
 * A fraction as percentage points: 0.1 is "10 percentage points", 0.025 is "2.5 percentage points", 0.01 is
 * "1 percentage point". A unit change for display only; rounded to a tenth of a point so no float noise shows.
 */
export function formatPoints(fraction: number): string {
  const points = Math.round(fraction * 1000) / 10;
  const text = Number.isInteger(points) ? `${points}` : points.toFixed(1);
  return `${text} percentage ${points === 1 ? "point" : "points"}`;
}

/** A fraction as a signed percentage: 0.125 is "+12.5%", -0.02 is "−2.0%", zero is unsigned. */
export function formatSignedPercent(fraction: number | null | undefined, digits = 1): string {
  if (fraction === null || fraction === undefined || Number.isNaN(fraction)) return "n/a";
  const text = Math.abs(fraction * 100).toFixed(digits);
  if (Number(text) === 0) return `${text}%`;
  return `${fraction > 0 ? "+" : "−"}${text}%`;
}

export function formatMoney(amount: number, opts: { signed?: boolean } = {}): string {
  const abs = Math.abs(amount).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (opts.signed) return amount > 0 ? `+$${abs}` : amount < 0 ? `−$${abs}` : `$${abs}`;
  return amount < 0 ? `−$${abs}` : `$${abs}`;
}

/** "42s ago", "6 min ago", "3h ago". `now` is injectable so the output is testable. */
export function formatAge(iso: string, now: Date = new Date()): string {
  const seconds = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

export function formatStart(iso: string, timeZone = "America/New_York"): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZone,
    timeZoneName: "short",
  }).format(new Date(iso));
}

export function formatDay(iso: string, timeZone = "America/New_York"): string {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone }).format(new Date(iso));
}

export function titleCase(key: string): string {
  return key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Swaps the ASCII hyphen in front of a figure for a true minus: "-199 to -110" is "−199 to −110". */
export function typographicMinus(label: string): string {
  return label.replace(/(^|[\s(])-(?=[$\d.])/g, "$1−");
}

/** A run of results in neutral words: "3 wins", "1 loss", "None". */
export function formatStreak(kind: string, length: number): string {
  if (length <= 0 || (kind !== "win" && kind !== "loss")) return "None";
  if (kind === "win") return `${length} ${length === 1 ? "win" : "wins"}`;
  return `${length} ${length === 1 ? "loss" : "losses"}`;
}

/** Width of an inline bar: `count` as a share of `total`, clamped to 0..1. Display only. */
export function shareOf(count: number, total: number): number {
  if (!Number.isFinite(count) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.max(0, Math.min(1, count / total));
}

/** An absolute timestamp for logs and admin tables: "Nov 16, 2:14 PM ET". */
export function formatDateTime(iso: string, timeZone = "America/New_York"): string {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone, timeZoneName: "short" }).format(new Date(iso));
}

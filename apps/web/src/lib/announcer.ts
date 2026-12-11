/**
 * F08 Clear Mode: the throttle for spoken price updates. One instance per page (owned by `ClearAnnouncer`) is the only
 * writer of the page's one polite live region. It speaks only for the row that holds keyboard focus, at most once
 * every `MIN_GAP_MS` per row, and only text that is on screen at that instant. It reads no clock of its own: the clock
 * and timers are injected, so it is tested with a fake clock. In the browser it is given `browserClock`, which reads
 * `performance.now()`, a monotonic clock: a wall-clock step (an NTP correction) cannot shorten the 10 seconds.
 *
 * Per mounted row it keeps `current` (the latest summary seen), `lastSpoken` (what the user is taken to know: the
 * row's last announcement, or its latest summary while it was not focused) and whether a timer is set. The time of a
 * row's last announcement is kept apart, by row key, for as long as the announcer lives, so a row that unmounts and
 * mounts again (a tab switched there and back) or a Clear Mode switched off and on is still inside its 10 seconds. Only
 * times less than 10 seconds old are kept: the others no longer hold anything back.
 */
export const MIN_GAP_MS = 10_000;

export interface Clock {
  now(): number;
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(id: unknown): void;
}

/**
 * The browser's clock for the announcer. `performance.now()` only moves forward, at the rate of real time, whatever is
 * done to the system clock; `Date.now()` would let a forward step make two announcements less than 10 real seconds
 * apart.
 */
export const browserClock: Clock = {
  now: () => performance.now(),
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (id) => globalThis.clearTimeout(id as ReturnType<typeof setTimeout>),
};

type Row = { current: string; lastSpoken: string; timer: unknown | null };

export class RowAnnouncer {
  private readonly rows = new Map<string, Row>();
  /** Row key to the time of its last announcement; survives `forget` and `reset`, pruned to the last 10 seconds. */
  private readonly spokeAt = new Map<string, number>();
  private focused: string | null = null;

  constructor(
    private readonly clock: Clock,
    private readonly speak: (text: string) => void,
  ) {}

  /** A row's summary, on every render where it changed. The first one for a row is never spoken. */
  update(key: string, summary: string): void {
    const row = this.rows.get(key);
    if (!row) {
      this.rows.set(key, { current: summary, lastSpoken: summary, timer: null });
      return;
    }
    row.current = summary;
    if (this.focused !== key) {
      row.lastSpoken = summary;
      return;
    }
    this.consider(key, row);
  }

  /** Focus alone never speaks. The row that had focus is blurred first. */
  focus(key: string): void {
    if (this.focused !== null && this.focused !== key) this.blur(this.focused);
    this.focused = key;
  }

  /** What was waiting is dropped, and what the row shows now counts as known. */
  blur(key: string): void {
    if (this.focused !== key) return;
    this.focused = null;
    const row = this.rows.get(key);
    if (!row) return;
    this.cancel(row);
    row.lastSpoken = row.current;
  }

  /** The row left the page: its state and its timer go, so the map holds only mounted rows. Its window stays. */
  forget(key: string): void {
    const row = this.rows.get(key);
    if (row) this.cancel(row);
    this.rows.delete(key);
    if (this.focused === key) this.focused = null;
    this.prune(this.clock.now());
  }

  /** Every timer is cancelled and every row forgotten (Clear Mode switched off, or the page unmounted). Windows stay. */
  reset(): void {
    for (const row of this.rows.values()) this.cancel(row);
    this.rows.clear();
    this.focused = null;
    this.prune(this.clock.now());
  }

  size(): number {
    return this.rows.size;
  }

  /** How many rows are still inside their 10 seconds (mounted or not). */
  windows(): number {
    return this.spokeAt.size;
  }

  private consider(key: string, row: Row): void {
    if (row.current === row.lastSpoken) {
      // A change and its reversal say nothing.
      this.cancel(row);
      return;
    }
    const now = this.clock.now();
    const lastAt = this.spokeAt.get(key);
    if (lastAt === undefined || now - lastAt >= MIN_GAP_MS) {
      this.cancel(row);
      this.say(key, row, now);
      return;
    }
    if (row.timer === null) row.timer = this.clock.setTimeout(() => this.fire(key), lastAt + MIN_GAP_MS - now);
  }

  private fire(key: string): void {
    const row = this.rows.get(key);
    if (!row) return;
    row.timer = null;
    if (this.focused !== key || row.current === row.lastSpoken) return;
    const now = this.clock.now();
    const lastAt = this.spokeAt.get(key);
    if (lastAt !== undefined && now - lastAt < MIN_GAP_MS) {
      // A timer that ran early is set again for the rest of the window.
      row.timer = this.clock.setTimeout(() => this.fire(key), lastAt + MIN_GAP_MS - now);
      return;
    }
    this.say(key, row, now);
  }

  private say(key: string, row: Row, now: number): void {
    row.lastSpoken = row.current;
    this.spokeAt.set(key, now);
    this.prune(now);
    this.speak(`Updated: ${row.current}`);
  }

  /** Drops the times that no longer hold a row back. */
  private prune(now: number): void {
    for (const [key, at] of this.spokeAt) if (now - at >= MIN_GAP_MS) this.spokeAt.delete(key);
  }

  private cancel(row: Row): void {
    if (row.timer !== null) this.clock.clearTimeout(row.timer);
    row.timer = null;
  }
}

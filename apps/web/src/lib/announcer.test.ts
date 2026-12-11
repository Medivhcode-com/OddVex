import { afterEach, describe, expect, it, vi } from "vitest";
import { browserClock, MIN_GAP_MS, RowAnnouncer, type Clock } from "@/lib/announcer";

/**
 * F08, the "Done when" line B: live announcements occur at most once per 10 seconds per focused row. A fake clock with
 * a manual time and a timer queue drives the class; no wall clock and no sleep.
 */
class FakeClock implements Clock {
  time = 0;
  private seq = 0;
  private timers = new Map<number, { at: number; fn: () => void }>();
  now = () => this.time;
  setTimeout = (fn: () => void, ms: number) => {
    const id = ++this.seq;
    this.timers.set(id, { at: this.time + ms, fn });
    return id;
  };
  clearTimeout = (id: unknown) => {
    this.timers.delete(id as number);
  };
  /** Moves the time to `to`, running every timer due on the way, in order. */
  advanceTo(to: number) {
    for (;;) {
      let next: [number, { at: number; fn: () => void }] | null = null;
      for (const entry of this.timers) if (entry[1].at <= to && (next === null || entry[1].at < next[1].at)) next = entry;
      if (next === null) break;
      this.timers.delete(next[0]);
      this.time = next[1].at;
      next[1].fn();
    }
    this.time = to;
  }
  pending() {
    return this.timers.size;
  }
  /** Runs every pending timer now, before it is due, as a browser that fires a timer early would. */
  fireEarly() {
    const due = [...this.timers.values()];
    this.timers.clear();
    for (const timer of due) timer.fn();
  }
}

function setup() {
  const clock = new FakeClock();
  const spoken: [number, string][] = [];
  const announcer = new RowAnnouncer(clock, (text) => spoken.push([clock.now(), text]));
  return { clock, spoken, announcer };
}

describe("RowAnnouncer", () => {
  it("uses a 10 second gap", () => {
    expect(MIN_GAP_MS).toBe(10_000);
  });

  it("announces at most once per 10 seconds per focused row", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(4_000);
    announcer.update("A", "A2");
    clock.advanceTo(7_000);
    announcer.update("A", "A3");
    clock.advanceTo(11_000);
    clock.advanceTo(12_000);
    announcer.update("A", "A4");
    clock.advanceTo(15_000);
    announcer.blur("A");
    clock.advanceTo(60_000);
    expect(spoken).toEqual([
      [1_000, "Updated: A1"],
      [11_000, "Updated: A3"],
    ]);
    expect(clock.pending()).toBe(0);
  });

  it("holds the 10 second line to the millisecond: a change at 9,999 ms waits for 10,000", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(5_000);
    announcer.update("A", "A1");
    clock.advanceTo(5_000 + MIN_GAP_MS - 1);
    announcer.update("A", "A2");
    expect(spoken).toEqual([[5_000, "Updated: A1"]]);
    clock.advanceTo(5_000 + MIN_GAP_MS);
    expect(spoken).toEqual([
      [5_000, "Updated: A1"],
      [15_000, "Updated: A2"],
    ]);
    // A change exactly 10 seconds after the last announcement is spoken at once.
    clock.advanceTo(25_000);
    announcer.update("A", "A3");
    expect(spoken.at(-1)).toEqual([25_000, "Updated: A3"]);
    expect(clock.pending()).toBe(0);
  });

  it("a change and its reversal say nothing", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(4_000);
    announcer.update("A", "A2");
    clock.advanceTo(7_000);
    announcer.update("A", "A1");
    clock.advanceTo(11_500);
    expect(spoken).toEqual([[1_000, "Updated: A1"]]);
    clock.advanceTo(12_000);
    announcer.update("A", "A2");
    expect(spoken).toEqual([
      [1_000, "Updated: A1"],
      [12_000, "Updated: A2"],
    ]);
  });

  it("an unfocused row never announces", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.update("B", "B0");
    announcer.focus("A");
    for (let t = 1; t <= 5; t += 1) {
      clock.advanceTo(t * 11_000);
      announcer.update("B", `B${t}`);
    }
    expect(spoken).toEqual([]);
  });

  it("the first render and refocusing announce nothing", () => {
    const { clock, spoken, announcer } = setup();
    announcer.focus("A");
    announcer.update("A", "A0");
    clock.advanceTo(20_000);
    announcer.blur("A");
    announcer.focus("A");
    announcer.update("A", "A0");
    clock.advanceTo(40_000);
    expect(spoken).toEqual([]);
  });

  it("a change made while unfocused is not spoken on a later focus", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(2_000);
    announcer.update("A", "A2"); // pending until 11,000
    announcer.blur("A"); // dropped
    announcer.update("A", "A3"); // unfocused
    clock.advanceTo(30_000);
    announcer.focus("A");
    clock.advanceTo(60_000);
    expect(spoken).toEqual([[1_000, "Updated: A1"]]);
    announcer.update("A", "A4");
    expect(spoken).toEqual([
      [1_000, "Updated: A1"],
      [60_000, "Updated: A4"],
    ]);
  });

  it("focusing another row blurs the first, and each row has its own window", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.update("B", "B0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(2_000);
    announcer.update("A", "A2"); // pending
    announcer.focus("B"); // A is blurred: A2 is dropped
    announcer.update("B", "B1");
    clock.advanceTo(30_000);
    expect(spoken).toEqual([
      [1_000, "Updated: A1"],
      [2_000, "Updated: B1"],
    ]);
  });

  it("forget drops a row and its timer", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(2_000);
    announcer.update("A", "A2");
    expect(clock.pending()).toBe(1);
    announcer.forget("A");
    expect(clock.pending()).toBe(0);
    expect(announcer.size()).toBe(0);
    clock.advanceTo(30_000);
    expect(spoken).toEqual([[1_000, "Updated: A1"]]);
  });

  it("a timer that runs early speaks nothing and waits for the rest of the window", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("A", "A0");
    announcer.focus("A");
    clock.advanceTo(1_000);
    announcer.update("A", "A1");
    clock.advanceTo(2_000);
    announcer.update("A", "A2");
    clock.advanceTo(5_000);
    clock.fireEarly();
    expect(spoken).toEqual([[1_000, "Updated: A1"]]);
    expect(clock.pending()).toBe(1);
    clock.advanceTo(10_999);
    expect(spoken).toHaveLength(1);
    clock.advanceTo(11_000);
    expect(spoken).toEqual([
      [1_000, "Updated: A1"],
      [11_000, "Updated: A2"],
    ]);
  });

  it("a row that unmounts and mounts again keeps its 10 seconds", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("r", "r0");
    announcer.focus("r");
    clock.advanceTo(1_000);
    announcer.update("r", "r1");
    // The row unmounts (a tab switched away) and mounts again with the same key, and is focused.
    clock.advanceTo(2_000);
    announcer.forget("r");
    announcer.update("r", "r1");
    announcer.focus("r");
    clock.advanceTo(3_000);
    announcer.update("r", "r2");
    expect(spoken).toEqual([[1_000, "Updated: r1"]]);
    clock.advanceTo(11_000);
    expect(spoken).toEqual([
      [1_000, "Updated: r1"],
      [11_000, "Updated: r2"],
    ]);
  });

  it("Clear Mode switched off and on keeps each row's 10 seconds, and old windows are let go", () => {
    const { clock, spoken, announcer } = setup();
    announcer.update("r", "r0");
    announcer.focus("r");
    clock.advanceTo(1_000);
    announcer.update("r", "r1");
    clock.advanceTo(2_000);
    announcer.reset();
    expect(announcer.size()).toBe(0);
    expect(announcer.windows()).toBe(1);
    announcer.update("r", "r1");
    announcer.focus("r");
    clock.advanceTo(4_000);
    announcer.update("r", "r2");
    expect(spoken).toHaveLength(1);
    clock.advanceTo(11_000);
    expect(spoken.at(-1)).toEqual([11_000, "Updated: r2"]);
    // Once a window is over it is dropped, so the memory is only the rows of the last 10 seconds.
    clock.advanceTo(30_000);
    announcer.forget("r");
    expect(announcer.windows()).toBe(0);
  });

  it("holds five invariants over 2,000 seeded random focus, blur, change, remount and timer events", () => {
    // mulberry32, seed 20261203: the same sequence on every run.
    let seed = 20261203;
    const random = () => {
      seed |= 0;
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    const clock = new FakeClock();
    const keys = ["R1", "R2", "R3"];
    // A model of what the user has on screen and what they were last told, kept by the test itself.
    const current = new Map<string, string>();
    const lastSpoken = new Map<string, string>();
    const lastAt = new Map<string, number>();
    let focused: string | null = null;
    const violations: string[] = [];
    const announcer = new RowAnnouncer(clock, (text) => {
      const now = clock.now();
      const key = keys.find((k) => text === `Updated: ${current.get(k)}`);
      if (key === undefined) return violations.push(`${now}: "${text}" is no row's current summary`);
      if (key !== focused) violations.push(`${now}: ${key} announced while not focused`);
      const previous = lastAt.get(key);
      if (previous !== undefined && now - previous < MIN_GAP_MS) violations.push(`${now}: ${key} announced ${now - previous} ms after the last`);
      if (lastSpoken.get(key) === current.get(key)) violations.push(`${now}: ${key} repeated what it last said`);
      lastAt.set(key, now);
      lastSpoken.set(key, current.get(key)!);
    });
    let counter = 0;
    for (const key of keys) {
      const text = `${key}-${counter++}`;
      current.set(key, text);
      lastSpoken.set(key, text);
      announcer.update(key, text);
    }
    let spokenCount = 0;
    for (let step = 0; step < 2_000; step += 1) {
      const roll = random();
      const key = keys[Math.floor(random() * keys.length)];
      if (roll < 0.15) {
        // Focusing a row blurs the one that had focus: what it shows counts as known.
        if (focused !== null && focused !== key) lastSpoken.set(focused, current.get(focused)!);
        focused = key;
        announcer.focus(key);
      } else if (roll < 0.25) {
        if (focused === key) {
          focused = null;
          lastSpoken.set(key, current.get(key)!);
        }
        announcer.blur(key);
      } else if (roll < 0.75) {
        // A change, or now and then a change back to a text the row had.
        const text = random() < 0.2 ? (lastSpoken.get(key) ?? `${key}-x`) : `${key}-${counter++}`;
        current.set(key, text);
        if (key !== focused) lastSpoken.set(key, text);
        announcer.update(key, text);
      } else if (roll < 0.8) {
        // The row unmounts and mounts again with the same key and its current text (a first render, never spoken).
        if (focused === key) focused = null;
        lastSpoken.set(key, current.get(key)!);
        announcer.forget(key);
        announcer.update(key, current.get(key)!);
      } else {
        clock.advanceTo(clock.now() + Math.floor(random() * 6_000));
      }
      // Liveness: a row that has stayed focused with something unsaid is spoken by lastAt + 10 s.
      if (focused !== null && current.get(focused) !== lastSpoken.get(focused)) {
        const due = (lastAt.get(focused) ?? -Infinity) + MIN_GAP_MS;
        if (clock.now() > due) violations.push(`${clock.now()}: ${focused} has an unsaid change past its window`);
      }
      spokenCount = lastAt.size;
    }
    expect(violations).toEqual([]);
    // Not vacuous: the sequence produced announcements for every row.
    expect(spokenCount).toBe(3);
  });
});

describe("browserClock", () => {
  afterEach(() => vi.restoreAllMocks());

  it("reads the monotonic clock, so a wall-clock step does not shorten the 10 seconds", () => {
    let wall = 1_700_000_000_000;
    let mono = 0;
    vi.spyOn(Date, "now").mockImplementation(() => wall);
    vi.spyOn(performance, "now").mockImplementation(() => mono);
    expect(browserClock.now()).toBe(0);

    const spoken: string[] = [];
    const announcer = new RowAnnouncer(browserClock, (text) => spoken.push(text));
    announcer.update("A", "A0");
    announcer.focus("A");
    announcer.update("A", "A1");
    // One real second later the system clock is stepped an hour forward.
    mono += 1_000;
    wall += 3_600_000;
    announcer.update("A", "A2");
    expect(spoken).toEqual(["Updated: A1"]);
    announcer.reset();
  });
});

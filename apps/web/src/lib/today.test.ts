import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { researchCookieValue, researchFor, scheduleRefresh, todayPath, todayView, type Today } from "@/lib/today";

const empty: Today = {
  as_of: "2026-03-14T19:30:00Z",
  rules: "today@1",
  needs_attention: false,
  message: "Nothing needs your attention right now.",
  cards: [],
  more: { settlements: 0, watchlist: 0, alerts: 0 },
  refresh: { live: false, interval_seconds: null },
};
const A = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6";
const B = "ffffeeeeddddccccbbbbaaaa99998888";

describe("todayPath", () => {
  it("is null while the flag is off or nobody is signed in, so /app is what it was before F04", () => {
    expect(todayPath({}, { id: A })).toBeNull();
    expect(todayPath({ today: false }, { id: A })).toBeNull();
    expect(todayPath({ today: true }, null)).toBeNull();
  });

  it("asks for Today with the research the signed-in account itself opened", () => {
    expect(todayPath({ today: true }, { id: A })).toBe("/v1/me/today");
    const cookie = researchCookieValue(A, "player:plr_nba_psl_1");
    expect(todayPath({ today: true }, { id: A }, cookie)).toBe("/v1/me/today?research=player%3Aplr_nba_psl_1");
  });

  it("never sends research another account opened on this browser", () => {
    const cookie = researchCookieValue(A, "event:evt_nba_20260315_3");
    expect(researchFor(cookie, A)).toBe("event:evt_nba_20260315_3");
    expect(researchFor(cookie, B)).toBeNull();
    expect(todayPath({ today: true }, { id: B }, cookie)).toBe("/v1/me/today");
  });

  it("ignores a cookie it did not write", () => {
    for (const value of ["", "event:evt_1", `${A}|team:x`, `${A}|event:a b`, `|event:evt_1`, `${A}|event:${"x".repeat(65)}`]) {
      expect(researchFor(value, A), value).toBeNull();
    }
    expect(researchCookieValue(A, "team:x")).toBeNull();
    expect(researchCookieValue("a|b", "event:evt_1")).toBeNull();
  });
});

describe("todayView", () => {
  it("renders the empty state from the API's own body: the sentence and no cards", () => {
    const view = todayView(empty);
    expect(view.message).toBe("Nothing needs your attention right now.");
    expect(view.cards).toEqual([]);
    expect(view.more).toEqual([]);
  });

  it("links to what did not fit", () => {
    const view = todayView({ ...empty, message: null, needs_attention: true, more: { settlements: 2, watchlist: 1, alerts: 0 } });
    expect(view.message).toBeNull();
    expect(view.more.map((link) => [link.text, link.href])).toEqual([
      ["2 more in the tracker", "/app/tracker"],
      ["1 more followed game", "/app/games"],
    ]);
  });
});

describe("scheduleRefresh: live refresh is the paid part", () => {
  afterEach(() => vi.useRealTimers());

  it("schedules nothing when the plan does not include it", () => {
    vi.useFakeTimers();
    const tick = vi.fn();
    const stop = scheduleRefresh({ live: false, interval_seconds: null }, { isActive: () => true, tick });
    expect(vi.getTimerCount()).toBe(0);
    vi.advanceTimersByTime(10 * 60_000);
    expect(tick).not.toHaveBeenCalled();
    stop();
  });

  it("fetches once per interval while the screen is visible, and stops when asked", () => {
    vi.useFakeTimers();
    const tick = vi.fn();
    let visible = true;
    const stop = scheduleRefresh({ live: true, interval_seconds: 60 }, { isActive: () => visible, tick });
    expect(vi.getTimerCount()).toBe(1);
    vi.advanceTimersByTime(59_999);
    expect(tick).toHaveBeenCalledTimes(0);
    vi.advanceTimersByTime(1);
    expect(tick).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(120_000);
    expect(tick).toHaveBeenCalledTimes(3);
    visible = false;
    vi.advanceTimersByTime(180_000);
    expect(tick).toHaveBeenCalledTimes(3);
    stop();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("the panel copies no rule", () => {
  it("does no odds arithmetic and reads the refresh decision from the API", () => {
    const source = readFileSync(path.resolve(__dirname, "../components/app/today-panel.tsx"), "utf8");
    expect(source).not.toMatch(/implied_probability\s*[*/+-]|decimal\s*[*/]|\bMath\./);
    expect(source).toContain("data.refresh");
    expect(source).not.toMatch(/\.plan\b|["']premium["']|mayUse/);
  });
});

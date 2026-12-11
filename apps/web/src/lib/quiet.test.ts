import { describe, expect, it } from "vitest";
import {
  QUIET_BANNER,
  QUIET_END_HREF,
  QUIET_END_QUESTION,
  QUIET_HIDDEN_PATHS,
  QUIET_PAUSED_TEXT,
  QUIET_SETTINGS_TEXT,
  isQuietHiddenPath,
  quietBannerKind,
  quietChanged,
  quietEnds,
  quietOn,
  quietPanelKind,
  quietReadOrder,
  quietSince,
  type QuietMode,
} from "./quiet";

const OFF: QuietMode = { on: false, source: null, since: null, until: null, own_break: false, plan_break: false };
const OWN: QuietMode = { on: true, source: "user", since: "2026-03-14T19:30:00Z", until: null, own_break: true, plan_break: false };
const PLAN: QuietMode = { on: true, source: "plan", since: "2026-03-14T00:00:00Z", until: "2026-03-19T00:00:00Z", own_break: false, plan_break: true };
const day = (iso: string) => new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "America/New_York" }).format(new Date(iso));

/**
 * The Settings sentences say what a break does, and must match P0.6's rules as built:
 * - OQ-45: game-start, final-score and other notifications that come due during a break are dropped, not sent later;
 *   price and line-move alerts are not evaluated during the break and are checked again when it ends.
 * - OQ-46: the two account emails a user asks for (confirm the address, reset the password) still arrive.
 * - OQ-49: prices are withheld from a signed-in viewer only.
 * A change to those rules must change these sentences, visibly, in review.
 */
describe("the Quiet Mode wording", () => {
  it("states P0.6's rules on notifications, alerts and emails exactly", () => {
    expect(QUIET_SETTINGS_TEXT).toEqual([
      "Take a break from betting markets.",
      "While Quiet Mode is on and you are signed in, OddVex hides current prices, lines and opportunity screens, and sends you no alerts or other notifications.",
      "Game alerts, bet results and other notifications that come due during the break are not sent later.",
      "Price and line alerts wait, and are checked again when the break ends.",
      "Emails you ask for, such as a password reset, still arrive.",
      "Your bets, records, settings and help stay available.",
      "It stays on until you end it.",
    ]);
  });

  it("names the paused screen and the banner plainly, and ending a break goes through Settings", () => {
    expect(QUIET_BANNER).toBe("Quiet Mode is on. Current prices, lines and alerts are paused until you end it.");
    expect(QUIET_PAUSED_TEXT).toContain("hidden while Quiet Mode is on");
    expect(QUIET_END_QUESTION).toBe("End Quiet Mode now? Current prices, lines and alerts come back.");
    expect(QUIET_END_HREF).toBe("/app/settings?quiet=end");
  });

  it("formats the start and a plan's end with the given date formatter", () => {
    expect(quietSince(OWN.since, day)).toBe("On since Mar 14");
    expect(quietSince(null, day)).toBe("On");
    expect(quietEnds(PLAN.until, day)).toBe("It ends Mar 18.");
    expect(quietEnds(null, day)).toBe("");
  });
});

describe("the hidden screens", () => {
  it("matches the exact path, and every path under a prefix entry, ignoring a trailing slash", () => {
    for (const path of ["/app", "/app/", "/app/odds", "/app/games", "/app/games/evt_1", "/app/props", "/app/props/ply_1", "/app/value", "/app/parlay", "/app/community", "/app/check", "/app/search"])
      expect(isQuietHiddenPath(path), path).toBe(true);
    for (const path of ["/app/tracker", "/app/alerts", "/app/settings", "/app/tools", "/app/assistant", "/app/community/leaderboard", "/app/oddsx", "/responsible-gambling", "/"])
      expect(isQuietHiddenPath(path), path).toBe(false);
    expect(QUIET_HIDDEN_PATHS.map((entry) => entry.path)).toEqual(["/app", "/app/games", "/app/odds", "/app/props", "/app/value", "/app/parlay", "/app/community", "/app/check", "/app/search"]);
  });
});

describe("the rules", () => {
  it("is paused only for a ready answer that says on", () => {
    expect(quietOn({ state: "ready", quiet: OWN })).toBe(true);
    expect(quietOn({ state: "ready", quiet: PLAN })).toBe(true);
    expect(quietOn({ state: "ready", quiet: OFF })).toBe(false);
    expect(quietOn({ state: "off" })).toBe(false);
    expect(quietOn({ state: "error" })).toBe(false);
  });

  it("sees a change in anything a screen shows", () => {
    expect(quietChanged({ state: "ready", quiet: OWN }, OWN)).toBe(false);
    expect(quietChanged({ state: "ready", quiet: OWN }, OFF)).toBe(true);
    expect(quietChanged({ state: "ready", quiet: OWN }, { ...OWN, since: "2026-03-14T20:00:00Z" })).toBe(true);
    expect(quietChanged({ state: "ready", quiet: PLAN }, { ...PLAN, until: null })).toBe(true);
    expect(quietChanged({ state: "error" }, OFF)).toBe(true);
  });

  it("drops the answer of a read that started before the latest change", () => {
    const order = quietReadOrder();
    const before = order.started();
    expect(before()).toBe(true);
    order.changed();
    expect(before()).toBe(false);
    const after = order.started();
    expect(after()).toBe(true);
    const alongside = order.started();
    expect(alongside()).toBe(true);
    order.changed();
    expect(after()).toBe(false);
    expect(alongside()).toBe(false);
  });

  it("picks the Settings panel: the switch, the error, the end-only form, or nothing", () => {
    expect(quietPanelKind(true, { state: "ready", quiet: OFF }, null)).toBe("full");
    expect(quietPanelKind(true, { state: "error" }, null)).toBe("error");
    // The read failed but the profile says the user's own break runs: it can still be ended.
    expect(quietPanelKind(true, { state: "error" }, { on: true, source: "user" })).toBe("end_only");
    expect(quietPanelKind(true, { state: "error" }, { on: true, source: "plan" })).toBe("error");
    expect(quietPanelKind(false, { state: "off" }, { on: true, source: "user" })).toBe("end_only");
    expect(quietPanelKind(false, { state: "off" }, { on: true, source: "plan" })).toBe("none");
    expect(quietPanelKind(false, { state: "off" }, { on: false, source: null })).toBe("none");
    expect(quietPanelKind(false, { state: "off" }, null)).toBe("none");
    expect(quietPanelKind(true, { state: "off" }, null)).toBe("none");
  });

  it("shows the banner on a kept screen only, with End Quiet Mode only for the user's own break", () => {
    expect(quietBannerKind({ state: "ready", quiet: OWN }, "/app/tracker")).toBe("own");
    expect(quietBannerKind({ state: "ready", quiet: { ...PLAN, own_break: true, source: "user" } }, "/app/tracker")).toBe("own");
    expect(quietBannerKind({ state: "ready", quiet: PLAN }, "/app/settings")).toBe("plan");
    expect(quietBannerKind({ state: "ready", quiet: OWN }, "/app/odds")).toBeNull();
    expect(quietBannerKind({ state: "ready", quiet: OFF }, "/app/tracker")).toBeNull();
    expect(quietBannerKind({ state: "off" }, "/app/tracker")).toBeNull();
    expect(quietBannerKind({ state: "error" }, "/app/tracker")).toBeNull();
  });
});

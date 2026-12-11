import { describe, expect, it } from "vitest";
import { APP_NAV, flagsForPath } from "./site";

describe("flagsForPath", () => {
  it("needs no flag for ordinary pages", () => {
    expect(flagsForPath("/app")).toEqual([]);
    expect(flagsForPath("/app/games/evt_1")).toEqual([]);
    expect(flagsForPath("/app/admin/users")).toEqual([]);
    expect(flagsForPath("/app/communityx")).toEqual([]);
  });
  it("matches exact paths, with or without a trailing slash", () => {
    expect(flagsForPath("/app/value")).toEqual(["value_screen"]);
    expect(flagsForPath("/app/value/")).toEqual(["value_screen"]);
    expect(flagsForPath("/app/value/more")).toEqual([]);
  });
  it("puts every community URL behind the community flag", () => {
    for (const path of ["/app/community", "/app/community/", "/app/community/picks/abc", "/app/community/profiles/someone", "/app/community/settings", "/app/community/anything/else"]) {
      expect(flagsForPath(path), path).toEqual(["community"]);
    }
    expect(flagsForPath("/app/admin/community")).toEqual(["community"]);
  });
  it("needs both flags for the leaderboard", () => {
    expect(flagsForPath("/app/community/leaderboard")).toEqual(["community", "community_leaderboard"]);
    expect(flagsForPath("/app/community/leaderboard/")).toEqual(["community", "community_leaderboard"]);
  });
  it("needs both flags for the Leak Report (F03)", () => {
    expect(flagsForPath("/app/tracker/leak")).toEqual(["leak_report", "snapshot_archive"]);
    expect(flagsForPath("/app/tracker/leak/")).toEqual(["leak_report", "snapshot_archive"]);
  });
  it("puts the records pack behind its flag (F05)", () => {
    expect(flagsForPath("/app/tracker/records")).toEqual(["records_pack"]);
    expect(flagsForPath("/app/tracker")).toEqual([]);
  });
  it("puts both scorecard pages and the navigation entry behind open_scorecards", () => {
    expect(flagsForPath("/app/scorecards")).toEqual(["open_scorecards"]);
    expect(flagsForPath("/app/scorecards/value_flags")).toEqual(["open_scorecards"]);
    expect(flagsForPath("/app/scorecardsx")).toEqual([]);
    expect(APP_NAV.find((item) => item.href === "/app/scorecards")?.flag).toBe("open_scorecards");
  });

  it("lists the community entry behind its flag", () => {
    expect(APP_NAV.find((item) => item.href === "/app/community")?.flag).toBe("community");
  });
});

describe("market search (F13)", () => {
  it("puts the search page behind its flag, and only the page itself", () => {
    expect(flagsForPath("/app/search")).toEqual(["market_search"]);
    expect(flagsForPath("/app/search/")).toEqual(["market_search"]);
    expect(flagsForPath("/app/searchx")).toEqual([]);
  });
  it("lists the Search entry behind the same flag, so it is hidden while the flag is off", () => {
    expect(APP_NAV.find((item) => item.href === "/app/search")?.flag).toBe("market_search");
  });
});

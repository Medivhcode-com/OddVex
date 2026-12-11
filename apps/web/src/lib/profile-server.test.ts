import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The app shell's profile read with the API replaced by a stub. Its calls are made by the Next server, so a browser
 * test cannot see them; this is where "off makes no call" is proved.
 */
const calls = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("server-only", () => ({}));
vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    constructor(
      public status: number,
      public code: string,
      message: string,
    ) {
      super(message);
    }
  }
  return { api: calls.api, ApiError };
});

const { getProfile, getProfileOptions } = await import("./profile-server");
const { ApiError } = await import("@/lib/api");

const DOC = {
  version: 2,
  updated_at: "2026-03-14T19:30:00Z",
  state: "NJ",
  books_held: ["summit"],
  odds_format: "decimal",
  unit_size: null,
  display_mode: "standard",
  quiet: { on: true, source: "user", since: "2026-03-14T19:30:00Z", until: null },
  plan_mode: "on",
};

beforeEach(() => calls.api.mockReset());

describe("getProfile", () => {
  it("asks the API nothing while the flag is off or nobody is signed in", async () => {
    expect(await getProfile(false, "user-1")).toEqual({ state: "off" });
    expect(await getProfile(true, null)).toEqual({ state: "off" });
    expect(await getProfileOptions(false, "user-1")).toBeNull();
    expect(await getProfileOptions(true, null)).toBeNull();
    expect(calls.api).not.toHaveBeenCalled();
  });

  it("reads the profile once with the session when the flag is on and someone is signed in, quiet and plan state included", async () => {
    calls.api.mockResolvedValueOnce(DOC);
    expect(await getProfile(true, "user-1")).toEqual({ state: "ready", profile: DOC });
    expect(calls.api).toHaveBeenCalledTimes(1);
    expect(calls.api).toHaveBeenCalledWith("/v1/me/profile", { auth: true });
  });

  it("tells a failed read apart from a flag switched off in between", async () => {
    calls.api.mockRejectedValueOnce(new ApiError(500, "server_error", "Something went wrong"));
    expect(await getProfile(true, "user-2")).toEqual({ state: "error" });
    calls.api.mockRejectedValueOnce(new ApiError(404, "feature_disabled", "This feature is not available"));
    expect(await getProfile(true, "user-3")).toEqual({ state: "off" });
  });

  it("reads a value a later build added as the default (for the odds format: not chosen)", async () => {
    // F08 made `clear` a known display mode; `large_print` stands for a value this build does not know.
    calls.api.mockResolvedValueOnce({ ...DOC, display_mode: "large_print", odds_format: "fractional" });
    expect(await getProfile(true, "user-4")).toEqual({ state: "ready", profile: { ...DOC, display_mode: "standard", odds_format: null } });
  });
});

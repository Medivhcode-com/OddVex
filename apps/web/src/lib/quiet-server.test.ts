import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * F11's server reads with the API, the flags and the session replaced by stubs. These calls are made by the Next server,
 * so a browser test cannot see them; this is where "off makes no call" is proved.
 */
const calls = vi.hoisted(() => ({ api: vi.fn(), flags: vi.fn(), user: vi.fn() }));
vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ unstable_rethrow: () => {} }));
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
vi.mock("@/lib/flags", () => ({ getFlags: calls.flags, flagOn: (flags: Record<string, boolean>, key: string) => flags[key] === true }));
vi.mock("@/lib/session", () => ({ currentUserForRender: calls.user }));

const { getQuietState, quietPaused, quietState } = await import("./quiet-server");
const { ApiError } = await import("@/lib/api");

const ON = { on: true, source: "user", since: "2026-03-14T19:30:00Z", until: null, own_break: true, plan_break: false };
const OFF = { on: false, source: null, since: null, until: null, own_break: false, plan_break: false };

beforeEach(() => {
  calls.api.mockReset();
  calls.flags.mockReset();
  calls.user.mockReset();
});

describe("getQuietState", () => {
  it("asks the API nothing while the flag is off or nobody is signed in", async () => {
    expect(await getQuietState(false, "user-1")).toEqual({ state: "off" });
    expect(await getQuietState(true, null)).toEqual({ state: "off" });
    expect(calls.api).not.toHaveBeenCalled();
  });

  it("reads Quiet Mode once with the session when the flag is on and someone is signed in", async () => {
    calls.api.mockResolvedValueOnce(ON);
    expect(await getQuietState(true, "user-2")).toEqual({ state: "ready", quiet: ON });
    expect(calls.api).toHaveBeenCalledTimes(1);
    expect(calls.api).toHaveBeenCalledWith("/v1/me/quiet", { auth: true });
  });

  it("reads a 404 or a 401 as off and any other failure as an error", async () => {
    calls.api.mockRejectedValueOnce(new ApiError(404, "feature_disabled", "This feature is not available"));
    expect(await getQuietState(true, "user-3")).toEqual({ state: "off" });
    calls.api.mockRejectedValueOnce(new ApiError(401, "invalid_token", "The access token is invalid or has expired"));
    expect(await getQuietState(true, "user-4")).toEqual({ state: "off" });
    calls.api.mockRejectedValueOnce(new ApiError(500, "server_error", "Something went wrong"));
    expect(await getQuietState(true, "user-5")).toEqual({ state: "error" });
    calls.api.mockRejectedValueOnce(new Error("network"));
    expect(await getQuietState(true, "user-6")).toEqual({ state: "error" });
  });
});

describe("quietPaused, the guard at the top of every hidden page", () => {
  it("makes no user or Quiet Mode call while the flag reads as off", async () => {
    calls.flags.mockResolvedValue({ quiet_mode: false, suppression_hook: true });
    expect(await quietPaused()).toBe(false);
    expect(await quietState()).toEqual({ state: "off" });
    expect(calls.user).not.toHaveBeenCalled();
    expect(calls.api).not.toHaveBeenCalled();
  });

  it("is true only for a signed-in user whose answer says on", async () => {
    calls.flags.mockResolvedValue({ quiet_mode: true });
    calls.user.mockResolvedValue({ id: "user-7" });
    calls.api.mockResolvedValueOnce(ON);
    expect(await quietPaused()).toBe(true);
    calls.user.mockResolvedValue({ id: "user-8" });
    calls.api.mockResolvedValueOnce(OFF);
    expect(await quietPaused()).toBe(false);
    calls.user.mockResolvedValue({ id: "user-9" });
    calls.api.mockRejectedValueOnce(new ApiError(500, "server_error", "Something went wrong"));
    expect(await quietPaused()).toBe(false);
  });

  it("is false for a signed-out viewer, and asks nothing about Quiet Mode", async () => {
    calls.flags.mockResolvedValue({ quiet_mode: true });
    calls.user.mockResolvedValue(null);
    expect(await quietPaused()).toBe(false);
    calls.user.mockRejectedValue(new Error("the API is down"));
    expect(await quietPaused()).toBe(false);
    expect(calls.api).not.toHaveBeenCalled();
  });
});

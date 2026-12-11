import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Every upstream call the Next server makes for a listed page, with the real `api()`, `getFlags`, `currentUser`,
 * `getProfile` and `dollarViewOn` (F06). Only `fetch`, the request's cookies and headers, and React's per-render
 * `cache` are stand-ins. Review round 2 found the flag-off page making one more `GET /v1/me` on a full render, and
 * three more calls on a soft navigation (where the layout is not rendered again); "off adds no call" is proved here.
 */
const memo = vi.hoisted(() => ({ maps: [] as Map<string, unknown>[] }));
vi.mock("react", async (original) => {
  const real = (await original()) as Record<string, unknown>;
  // React's server `cache`: one result per arguments within one render, forgotten when the next render starts.
  return {
    ...real,
    cache: (fn: (...args: unknown[]) => unknown) => {
      const map = new Map<string, unknown>();
      memo.maps.push(map);
      return (...args: unknown[]) => {
        const key = JSON.stringify(args);
        if (!map.has(key)) map.set(key, fn(...args));
        return map.get(key);
      };
    },
  };
});
const request = vi.hoisted(() => ({ token: "tok" as string | null, fromRouter: false }));
vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  // A soft navigation is a request from the app router, which sends the `RSC` header.
  headers: async () => new Headers(request.fromRouter ? { rsc: "1" } : {}),
  cookies: async () => ({ get: () => (request.token ? { value: request.token } : undefined), delete: () => {} }),
}));

const server = vi.hoisted(() => ({ flags: {} as Record<string, boolean>, flagsStatus: 200, profile: {} as Record<string, unknown>, calls: [] as string[] }));
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
vi.stubGlobal("fetch", async (url: string) => {
  const path = String(url).replace(/^https?:\/\/[^/]+/, "");
  server.calls.push(path);
  if (path === "/v1/flags") {
    if (server.flagsStatus !== 200) return new Response("{}", { status: server.flagsStatus, headers: { "content-type": "application/json" } });
    return json({ flags: server.flags });
  }
  if (path === "/v1/me") return json({ id: "u1", email: "a@example.test", display_name: "A", role: "user" });
  if (path === "/v1/me/profile") return json(server.profile);
  return json([]);
});

const { api } = await import("./api");
const { flagOn, getFlags } = await import("./flags");
const { currentUser } = await import("./session");
const { getProfile } = await import("./profile-server");
const { PROFILE_FLAG } = await import("./profile");
const { FLAG_MEMORY_MS, forgetDollarFlag } = await import("./dollar-view-server");

const DOC = { state: "NY", books_held: [], odds_format: "american", unit_size: null, version: 1 };
let clock = 1_000_000;

/** The calls of a full render, whose layout reads run side by side (their order is not fixed). */
const sorted = () => [...server.calls].sort();

/** A new request: React's per-render cache starts empty. */
function newRender() {
  for (const map of memo.maps) map.clear();
  server.calls.length = 0;
}

/** What `app/app/layout.tsx` reads, then what `app/app/value/page.tsx` reads. */
async function fullRender() {
  newRender();
  request.fromRouter = false;
  const [user, flags] = await Promise.all([currentUser(), getFlags()]);
  await getProfile(flagOn(flags, PROFILE_FLAG), user?.id ?? null);
  await softNavigation(false);
}

/** A soft navigation renders the page segment only: the layout's reads are not made again. */
async function softNavigation(fresh = true) {
  if (fresh) {
    newRender();
    request.fromRouter = true;
  }
  await currentUser();
  await api("/v1/value");
}

beforeEach(() => {
  forgetDollarFlag();
  vi.spyOn(Date, "now").mockImplementation(() => clock);
  request.token = "tok";
  server.flags = { profile_settings: true, dollar_view: false };
  server.profile = DOC;
  server.flagsStatus = 200;
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("the dollar_view flag off (the state this merges in)", () => {
  it("a full render makes exactly the layout's and the page's calls, each once", async () => {
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/me", "/v1/me/profile", "/v1/value"]);
  });

  it("a soft navigation makes only the page's calls", async () => {
    await fullRender();
    clock += FLAG_MEMORY_MS - 1;
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/value"]);
  });

  it("a soft navigation on a server that has not read the flags lately reads them once, and nothing about the user", async () => {
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/flags", "/v1/value"]);
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/value"]);
  });

  it("with profile_settings off too, or signed out, nothing more is read", async () => {
    server.flags = { profile_settings: false, dollar_view: true };
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/me", "/v1/value"]);
    forgetDollarFlag();
    request.token = null;
    server.flags = { profile_settings: true, dollar_view: false };
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/value"]);
  });

  it("a full page load reads the flags with the layout, so a flag switched on shows at once", async () => {
    await fullRender();
    server.flags = { profile_settings: true, dollar_view: true };
    server.profile = { ...DOC, dollar_view: true };
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/value"]);
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/me", "/v1/me/profile", "/v1/value?dollar_view=true"]);
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/me/profile", "/v1/value?dollar_view=true"]);
  });

  it("a flags read that failed is not remembered", async () => {
    server.flagsStatus = 503;
    await softNavigation();
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/flags", "/v1/value"]);
  });
});

describe("the dollar_view flag on", () => {
  beforeEach(() => {
    server.flags = { profile_settings: true, dollar_view: true };
  });

  it("a full render asks for dollars with no call beyond the layout's", async () => {
    server.profile = { ...DOC, dollar_view: true };
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/me", "/v1/me/profile", "/v1/value?dollar_view=true"]);
  });

  it("a soft navigation reads the profile once and the user once", async () => {
    server.profile = { ...DOC, dollar_view: true };
    await fullRender();
    await softNavigation();
    expect(server.calls).toEqual(["/v1/me", "/v1/me/profile", "/v1/value?dollar_view=true"]);
  });

  it("an account whose profile holds false gets no parameter", async () => {
    server.profile = { ...DOC, dollar_view: false };
    await fullRender();
    expect(sorted()).toEqual(["/v1/flags", "/v1/me", "/v1/me/profile", "/v1/value"]);
  });
});

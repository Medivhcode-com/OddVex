import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The server `api()` with Dollar View (F06), with the request and the profile read replaced by stubs. These calls are
 * made by the Next server, so a browser test cannot see them; this is where "off adds nothing" is proved.
 */
const upstream = vi.fn<(url: string, init: RequestInit) => Promise<Response>>();
vi.stubGlobal("fetch", upstream);

const state = vi.hoisted(() => ({ on: false, asked: 0 }));
vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  headers: async () => new Headers(),
  cookies: async () => ({ get: () => undefined, delete: () => {} }),
}));
vi.mock("@/lib/dollar-view-server", () => ({
  dollarViewOn: async () => {
    state.asked += 1;
    return state.on;
  },
}));

const { api } = await import("./api");
const { clientApi } = await import("./client-api");
const { setBrowserDollarView } = await import("./dollar-view");

const ok = () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } });

beforeEach(() => {
  upstream.mockReset();
  upstream.mockImplementation(async () => ok());
  state.on = false;
  state.asked = 0;
  setBrowserDollarView(false);
});

const lastUrl = () => String(upstream.mock.calls.at(-1)?.[0]);

describe("api() and Dollar View", () => {
  it("adds dollar_view=true to a Dollar View request when the profile holds it", async () => {
    state.on = true;
    await api("/v1/events", { query: { league: "nba" } });
    expect(lastUrl()).toMatch(/\/v1\/events\?league=nba&dollar_view=true$/);
    await api("/v1/bets/abc", { auth: true });
    expect(lastUrl()).toMatch(/\/v1\/bets\/abc\?dollar_view=true$/);
    await api("/v1/quant/ev", { method: "POST", body: {} });
    expect(lastUrl()).toMatch(/\/v1\/quant\/ev\?dollar_view=true$/);
  });

  it("adds nothing while the profile does not hold it", async () => {
    await api("/v1/events/abc/odds", { query: { market: "spread" } });
    expect(lastUrl()).toMatch(/\/v1\/events\/abc\/odds\?market=spread$/);
    expect(state.asked).toBe(1);
  });

  it("never asks for any other request, so the profile read cannot ask for itself", async () => {
    state.on = true;
    for (const path of ["/v1/flags", "/v1/me", "/v1/me/profile", "/v1/bets/summary", "/v1/events/abc/line-history", "/v1/meta"]) {
      await api(path);
      expect(lastUrl().includes("dollar_view"), path).toBe(false);
    }
    expect(state.asked).toBe(0);
  });
});

describe("clientApi() and Dollar View", () => {
  it("adds the parameter to a calculator call only while the provider says so", async () => {
    await clientApi("/v1/quant/no-vig", { body: { odds: [-110, -110] } });
    expect(lastUrl()).toBe("/api/ov/v1/quant/no-vig");
    setBrowserDollarView(true);
    await clientApi("/v1/quant/no-vig", { body: { odds: [-110, -110] } });
    expect(lastUrl()).toBe("/api/ov/v1/quant/no-vig?dollar_view=true");
    await clientApi("/v1/me/profile", { method: "PATCH", body: { dollar_view: true } });
    expect(lastUrl()).toBe("/api/ov/v1/me/profile");
  });
});

import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * F11's banner and Settings panel, rendered as the server sends them. What happens on a press (the request body, the
 * confirm step's focus, Escape, a refusal) is exercised in the browser by `e2e/quiet-mode.spec.ts`.
 */
const nav = vi.hoisted(() => ({ pathname: "/app/tracker", search: "" }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ refresh: () => {} }),
  useSearchParams: () => new URLSearchParams(nav.search),
}));

const { QuietBanner, QuietModePanel, QuietProvider } = await import("@/components/app/quiet");
type Load = Parameters<typeof QuietProvider>[0]["load"];

const OWN = { on: true, source: "user" as const, since: "2026-03-14T19:30:00Z", until: null, own_break: true, plan_break: false };
const PLAN = { on: true, source: "plan" as const, since: "2026-03-14T00:00:00Z", until: "2026-03-19T00:00:00Z", own_break: false, plan_break: true };
const OFF = { on: false, source: null, since: null, until: null, own_break: false, plan_break: false };

const words = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();

function inShell(load: Load, child: ReactNode): string {
  // `children` is passed as the third argument; the cast says the props object needs no `children` key of its own.
  const props = { flagOn: load.state !== "off", load } as Parameters<typeof QuietProvider>[0];
  return renderToStaticMarkup(createElement(QuietProvider, props, child));
}

beforeEach(() => {
  nav.pathname = "/app/tracker";
});

describe("the Quiet Mode banner", () => {
  it("shows on a screen that stays reachable, with End Quiet Mode leading to the Settings confirm step", () => {
    const html = inShell({ state: "ready", quiet: OWN }, createElement(QuietBanner));
    expect(html).toContain('data-testid="quiet-banner"');
    expect(words(html)).toContain("Quiet Mode is on. Current prices, lines and alerts are paused until you end it.");
    expect(html).toContain('href="/app/settings?quiet=end"');
    expect(words(html)).toContain("End Quiet Mode");
    expect(html).toContain('href="/app/tracker"');
    expect(html).toContain('href="tel:+18006973738"');
  });

  it("is not shown on a hidden screen, which shows the paused screen instead", () => {
    nav.pathname = "/app/odds";
    expect(inShell({ state: "ready", quiet: OWN }, createElement(QuietBanner))).toBe("");
    nav.pathname = "/app/games/evt_1";
    expect(inShell({ state: "ready", quiet: OWN }, createElement(QuietBanner))).toBe("");
  });

  it("is not shown while off, on an error, or with no answer", () => {
    for (const load of [{ state: "off" }, { state: "error" }, { state: "ready", quiet: OFF }] as Load[]) {
      expect(inShell(load, createElement(QuietBanner))).toBe("");
    }
  });

  it("says Plan Mode started a plan's break, with its end, and offers no end button", () => {
    const html = inShell({ state: "ready", quiet: PLAN }, createElement(QuietBanner));
    expect(words(html)).toContain("Quiet Mode is on. Plan Mode started this break. It ends Mar 18.");
    expect(html).not.toContain("quiet=end");
  });
});

describe("the Quiet Mode panel in Settings", () => {
  const panel = (props: Parameters<typeof QuietModePanel>[0]) => inShell(props.load, createElement(QuietModePanel, props));

  it("is a labelled switch with its status, off and on", () => {
    const off = panel({ flagOn: true, load: { state: "ready", quiet: OFF }, profileQuiet: null });
    expect(off).toMatch(/role="switch" aria-checked="false" aria-labelledby="[^"]+" aria-describedby="[^"]+"/);
    expect(words(off)).toContain("Take a break from betting markets.");
    expect(off).toMatch(/role="status" aria-live="polite"[^>]*>Off</);
    const on = panel({ flagOn: true, load: { state: "ready", quiet: OWN }, profileQuiet: null });
    expect(on).toContain('aria-checked="true"');
    expect(words(on)).toContain("On since Mar 14");
    expect(on).not.toContain('data-testid="quiet-confirm"');
  });

  it("opens straight on the confirm step from End Quiet Mode, and only for the user's own break", () => {
    const html = panel({ flagOn: true, load: { state: "ready", quiet: OWN }, profileQuiet: null, confirmEnd: true });
    expect(html).toContain('data-testid="quiet-confirm"');
    expect(words(html)).toContain("End Quiet Mode now? Current prices, lines and alerts come back.");
    expect(words(html).indexOf("Keep it on")).toBeLessThan(words(html).lastIndexOf("End Quiet Mode"));
    const off = panel({ flagOn: true, load: { state: "ready", quiet: OFF }, profileQuiet: null, confirmEnd: true });
    expect(off).not.toContain('data-testid="quiet-confirm"');
  });

  it("shows a plan's break with no end button: the switch is the user's own break only", () => {
    const html = panel({ flagOn: true, load: { state: "ready", quiet: PLAN }, profileQuiet: null, confirmEnd: true });
    expect(html).toContain('aria-checked="false"');
    expect(words(html)).toContain("Plan Mode started this break. It ends Mar 18.");
    expect(html).not.toContain('data-testid="quiet-confirm"');
  });

  it("disables the switch and says so when Quiet Mode could not be loaded", () => {
    const html = panel({ flagOn: true, load: { state: "error" }, profileQuiet: null });
    expect(html).toMatch(/role="switch"[^>]*disabled=""/);
    expect(words(html)).toContain("Quiet Mode could not be loaded. Try again.");
  });

  it("offers the end-only form when the read failed but the profile says the user's own break runs", () => {
    const html = panel({ flagOn: true, load: { state: "error" }, profileQuiet: { on: true, source: "user" } });
    expect(html).toContain('data-testid="quiet-end-only"');
    expect(words(html)).not.toContain("Quiet Mode could not be loaded. Try again.");
    const plan = panel({ flagOn: true, load: { state: "error" }, profileQuiet: { on: true, source: "plan" } });
    expect(words(plan)).toContain("Quiet Mode could not be loaded. Try again.");
  });

  it("with the flag off, offers only the end-only form for the user's own stored break, and nothing otherwise", () => {
    const html = panel({ flagOn: false, load: { state: "off" }, profileQuiet: { on: true, source: "user" } });
    expect(html).toContain('data-testid="quiet-end-only"');
    expect(words(html)).toContain("Quiet Mode is on.");
    expect(html).not.toContain('role="switch"');
    expect(panel({ flagOn: false, load: { state: "off" }, profileQuiet: { on: true, source: "plan" } })).toBe("");
    expect(panel({ flagOn: false, load: { state: "off" }, profileQuiet: null })).toBe("");
  });
});

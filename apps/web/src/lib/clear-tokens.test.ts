import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/**
 * F08 Clear Mode's "high contrast" claim, checked on the tokens themselves rather than on whichever elements happen
 * to render in an end-to-end run. Reads the `[data-display="clear"]` token blocks of `globals.css` for each theme and
 * requires, with WCAG 2.2 contrast:
 * - every text token at 7:1 or more (1.4.6, the AAA level) on `bg`, `surface`, `raised`, and on every `*-soft` tint
 *   laid over each of them;
 * - the inverted pairs at 7:1: `accent-ink` on `accent` (unread badge, primary buttons) and `bg` on `text` (the pressed
 *   odds format toggle);
 * - every border token at 3:1 or more (1.4.11) on `surface`.
 */
const CSS = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

type RGB = [number, number, number];
type Color = { rgb: RGB; alpha: number };
type Tokens = Record<string, Color>;

const TEXT = ["text", "muted", "accent", "second", "warn", "error"];
const GROUNDS = ["bg", "surface", "raised"];
const SOFT = ["accent-soft", "second-soft", "warn-soft", "error-soft"];
const BORDERS = ["border", "border-strong"];

function parseColor(value: string): Color {
  const hex = value.match(/^#([0-9a-f]{6})$/i);
  if (hex) return { rgb: [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)) as RGB, alpha: 1 };
  const rgb = value.match(/^rgb\(\s*(\d+)\s+(\d+)\s+(\d+)\s*(?:\/\s*([\d.]+)\s*)?\)$/);
  if (rgb) return { rgb: [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])], alpha: rgb[4] === undefined ? 1 : Number(rgb[4]) };
  throw new Error(`cannot read the colour ${value}`);
}

/** The custom properties of every rule whose selector list matches `test`, in file order. */
function tokens(test: (selector: string) => boolean): Tokens {
  const out: Tokens = {};
  for (const match of CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selector = match[1].replace(/\/\*[\s\S]*?\*\//g, "").trim();
    if (!test(selector)) continue;
    for (const declaration of match[2].matchAll(/--ov-([a-z-]+)\s*:\s*([^;]+);/g)) out[declaration[1]] = parseColor(declaration[2].trim());
  }
  return out;
}

const isClear = (s: string) => s.includes('[data-display="clear"]');
const isLight = (s: string) => s.includes('[data-theme="light"]');
const CLEAR = {
  dark: tokens((s) => isClear(s) && !isLight(s)),
  light: tokens((s) => isClear(s) && isLight(s)),
};
const STANDARD_LIGHT = tokens((s) => s === ':root[data-theme="light"]');

function luminance([r, g, b]: RGB): number {
  const lin = (c: number) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
function contrast(a: RGB, b: RGB): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
function over(top: Color, ground: RGB): RGB {
  return top.rgb.map((c, i) => Math.round(c * top.alpha + ground[i] * (1 - top.alpha))) as RGB;
}

/** Every background a text token can sit on: the three grounds, and each soft tint over each of them. */
function backgrounds(t: Tokens): [string, RGB][] {
  const out: [string, RGB][] = GROUNDS.map((g) => [g, t[g].rgb]);
  for (const soft of SOFT) for (const g of GROUNDS) out.push([`${soft} over ${g}`, over(t[soft], t[g].rgb)]);
  return out;
}

function failures(t: Tokens): string[] {
  const out: string[] = [];
  for (const fg of TEXT) {
    for (const [name, ground] of backgrounds(t)) {
      const ratio = contrast(t[fg].rgb, ground);
      if (ratio < 7) out.push(`${fg} on ${name}: ${ratio.toFixed(2)}`);
    }
  }
  for (const [fg, bg] of [
    ["accent-ink", "accent"],
    ["bg", "text"],
  ]) {
    const ratio = contrast(t[fg].rgb, t[bg].rgb);
    if (ratio < 7) out.push(`${fg} on ${bg}: ${ratio.toFixed(2)}`);
  }
  for (const border of BORDERS) {
    const ratio = contrast(t[border].rgb, t.surface.rgb);
    if (ratio < 3) out.push(`${border} on surface: ${ratio.toFixed(2)}`);
  }
  return out;
}

describe("Clear Mode tokens", () => {
  it.each(["dark", "light"] as const)("the %s theme meets 7:1 text and 3:1 borders on every pair", (theme) => {
    const t = CLEAR[theme];
    for (const name of [...TEXT, ...GROUNDS, ...SOFT, ...BORDERS, "accent-ink"]) expect(t[name], `${theme} --ov-${name}`).toBeDefined();
    for (const name of [...TEXT, ...GROUNDS, ...BORDERS, "accent-ink"]) expect(t[name].alpha, `${theme} --ov-${name} is opaque`).toBe(1);
    expect(failures(t)).toEqual([]);
  });

  it("overrides every token the standard themes define", () => {
    const names = Object.keys(STANDARD_LIGHT).sort();
    expect(names.length).toBeGreaterThan(15);
    expect(Object.keys(CLEAR.dark).sort()).toEqual(names);
    expect(Object.keys(CLEAR.light).sort()).toEqual(names);
  });

  it("is not empty: the standard light tokens fail the same check", () => {
    // Light `muted` #515F75 is about 6.5:1 on white, so a test that passed on these would prove nothing.
    expect(failures(STANDARD_LIGHT).some((f) => f.startsWith("muted on surface"))).toBe(true);
  });
});

/** A selector list split at its top-level commas, not at those inside `:is(...)`. */
function selectorList(list: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < list.length; i++) {
    if (list[i] === "(") depth++;
    else if (list[i] === ")") depth--;
    else if (list[i] === "," && depth === 0) {
      out.push(list.slice(start, i).trim());
      start = i + 1;
    }
  }
  out.push(list.slice(start).trim());
  return out;
}

/** Every rule of the file: its selectors, without comments, and its declarations. */
const RULES = [...CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((match) => ({
  selectors: selectorList(match[1].replace(/\/\*[\s\S]*?\*\//g, "").trim()),
  body: match[2],
}));

/**
 * Tap to Explain (F07) figures sit close together in table cells and in the list under a line chart. With its flags
 * on, the Clear Mode audit (WCAG 2.2, 2.5.8) found them under 24 px tall there.
 */
describe("Clear Mode targets", () => {
  const explain = RULES.filter((rule) => rule.selectors.some((selector) => selector.includes("[data-explain-id]")));

  it("styles Tap to Explain figures in Clear Mode only, so standard mode keeps its layout", () => {
    expect(explain.length).toBeGreaterThan(0);
    for (const rule of explain) {
      for (const selector of rule.selectors) expect(selector.startsWith('[data-display="clear"] '), selector).toBe(true);
    }
  });

  it("makes the figures in table cells and in that list at least 24 px tall", () => {
    const tall = explain.filter(
      (rule) => /\bdisplay:\s*inline-block;/.test(rule.body) && /\bmin-height:\s*24px;/.test(rule.body) && /\bline-height:\s*24px;/.test(rule.body),
    );
    const covered = tall.flatMap((rule) => rule.selectors);
    expect(covered).toContain('[data-display="clear"] td :is(a, button)[data-explain-id]');
    expect(covered).toContain('[data-display="clear"] li > :is(a, button)[data-explain-id]');
  });
});

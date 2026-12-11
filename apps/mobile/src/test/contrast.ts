/** WCAG 2.2 contrast for the F08 Clear Mode checks (theme.test.ts and the tree audit in a11y.ts). */
export type RGBA = { r: number; g: number; b: number; a: number };

/** `#RGB`, `#RRGGBB`, `rgb(...)` or `rgba(...)`; null for anything else (a named colour, a platform colour). */
export function parseColor(value: unknown): RGBA | null {
  if (typeof value !== 'string') return null;
  const text = value.trim();
  if (text === 'transparent') return { r: 0, g: 0, b: 0, a: 0 };
  let match = text.match(/^#([0-9a-f]{3})$/i);
  if (match) {
    const [r, g, b] = match[1].split('').map((c) => parseInt(c + c, 16));
    return { r, g, b, a: 1 };
  }
  match = text.match(/^#([0-9a-f]{6})$/i);
  if (match) return { r: parseInt(match[1].slice(0, 2), 16), g: parseInt(match[1].slice(2, 4), 16), b: parseInt(match[1].slice(4, 6), 16), a: 1 };
  match = text.match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)$/);
  if (match) return { r: Number(match[1]), g: Number(match[2]), b: Number(match[3]), a: match[4] === undefined ? 1 : Number(match[4]) };
  return null;
}

/** `top` laid over the opaque `ground`. */
export function over(top: RGBA, ground: RGBA): RGBA {
  const mix = (t: number, g: number) => Math.round(t * top.a + g * (1 - top.a));
  return { r: mix(top.r, ground.r), g: mix(top.g, ground.g), b: mix(top.b, ground.b), a: 1 };
}

function luminance({ r, g, b }: RGBA): number {
  const lin = (c: number) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

export function contrast(a: RGBA, b: RGBA): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

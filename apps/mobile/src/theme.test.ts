import { contrast, over, parseColor, type RGBA } from '@/test/contrast';
import { colors, type ThemeColors } from '@/theme';

/**
 * F08 Clear Mode's palettes: every text colour at 7:1 or more (WCAG 1.4.6) on every background a screen puts it on,
 * pressed states included (a pressed row or chip takes `raised`), and on each soft tint over each of them; the
 * inverted pairs (accent ink on accent, background on text) at 7:1; borders at 3:1 (1.4.11) on surface.
 */
const TEXT: (keyof ThemeColors)[] = ['text', 'muted', 'accent', 'second', 'warn', 'error'];
const GROUNDS: (keyof ThemeColors)[] = ['bg', 'surface', 'raised'];
const TINTS: (keyof ThemeColors)[] = ['accentSoft', 'warnSoft', 'errorSoft'];

function color(theme: ThemeColors, key: keyof ThemeColors): RGBA {
  const parsed = parseColor(theme[key]);
  if (!parsed) throw new Error(`cannot read ${key}: ${theme[key]}`);
  return parsed;
}

function failures(theme: ThemeColors): string[] {
  const out: string[] = [];
  const backgrounds: [string, RGBA][] = GROUNDS.map((g) => [g, color(theme, g)]);
  for (const tint of TINTS) for (const g of GROUNDS) backgrounds.push([`${tint} over ${g}`, over(color(theme, tint), color(theme, g))]);
  for (const fg of TEXT) {
    for (const [name, ground] of backgrounds) {
      const ratio = contrast(color(theme, fg), ground);
      if (ratio < 7) out.push(`${fg} on ${name}: ${ratio.toFixed(2)}`);
    }
  }
  for (const [fg, bg] of [
    ['accentInk', 'accent'],
    ['bg', 'text'],
  ] as const) {
    const ratio = contrast(color(theme, fg), color(theme, bg));
    if (ratio < 7) out.push(`${fg} on ${bg}: ${ratio.toFixed(2)}`);
  }
  for (const border of ['border', 'borderStrong'] as const) {
    const ratio = contrast(color(theme, border), color(theme, 'surface'));
    if (ratio < 3) out.push(`${border} on surface: ${ratio.toFixed(2)}`);
  }
  return out;
}

describe('Clear palettes meet 7:1 text and 3:1 non-text', () => {
  it.each(['clearDark', 'clearLight'] as const)('%s', (name) => {
    for (const key of [...TEXT, ...GROUNDS, 'accentInk', 'border', 'borderStrong'] as const) expect(color(colors[name], key).a).toBe(1);
    expect(failures(colors[name])).toEqual([]);
  });

  it('has every colour the standard palettes have', () => {
    expect(Object.keys(colors.clearDark).sort()).toEqual(Object.keys(colors.dark).sort());
    expect(Object.keys(colors.clearLight).sort()).toEqual(Object.keys(colors.light).sort());
  });

  it('is not empty: the standard light palette fails the same check', () => {
    expect(failures(colors.light).some((f) => f.startsWith('muted on surface'))).toBe(true);
  });
});

import { isSurfacePath } from '@/api/surface-paths';

type Fs = { readFileSync(path: string, encoding: 'utf8'): string };
const { readFileSync } = jest.requireActual<Fs>('fs');
declare const __dirname: string;
type Operation = { 'x-oddvex-surface'?: string };
const openapi = JSON.parse(readFileSync(`${__dirname}/../../../../services/api/openapi.json`, 'utf8')) as {
  paths: Record<string, Record<string, Operation>>;
};

const sample = (template: string) => template.replace(/\{[^}]+\}/g, 'evt_nba_1');
const marked = new Set(
  Object.entries(openapi.paths)
    .filter(([, item]) => Object.values(item).some((operation) => typeof operation === 'object' && operation['x-oddvex-surface']))
    .map(([template]) => sample(template)),
);

describe('isSurfacePath', () => {
  it('matches every operation the API marks with x-oddvex-surface', () => {
    expect(marked.size).toBeGreaterThanOrEqual(15);
    for (const path of marked) expect([path, isSurfacePath(path)]).toEqual([path, true]);
  });

  it('matches nothing the API does not mark, and ignores the query string', () => {
    for (const template of Object.keys(openapi.paths)) {
      const path = sample(template);
      if (!marked.has(path)) expect([path, isSurfacePath(path)]).toEqual([path, false]);
    }
    expect(isSurfacePath('/v1/value?league=nba')).toBe(true);
    expect(isSurfacePath('/v1/meta?x=/v1/value')).toBe(false);
  });
});

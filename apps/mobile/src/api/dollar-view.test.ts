import { DOLLAR_REQUESTS, isDollarRequest, withDollarView } from '@/api/dollar-view';

/**
 * Dollar View (F06): the mobile list of requests that may carry `dollar_view` is exactly the operations that declare
 * the parameter in the published schema, so a screen cannot ask for amounts the API does not give, and no other
 * request (the profile read among them) ever carries it.
 */
declare const __dirname: string;
const { readFileSync } = jest.requireActual<{ readFileSync(path: string, encoding: 'utf8'): string }>('fs');
const { resolve } = jest.requireActual<{ resolve(...parts: string[]): string }>('path');

type Operation = { operationId?: string; parameters?: { name: string; in: string }[] };
const openapi = JSON.parse(readFileSync(resolve(__dirname, '../../../../services/api/openapi.json'), 'utf8')) as {
  paths: Record<string, Record<string, Operation>>;
};

function operations() {
  const found: { method: string; sample: string; id: string; dollars: boolean }[] = [];
  for (const [template, item] of Object.entries(openapi.paths)) {
    for (const [method, operation] of Object.entries(item)) {
      if (typeof operation !== 'object' || !operation.operationId) continue;
      found.push({
        method: method.toUpperCase(),
        sample: template.replace(/\{[^}]+\}/g, 'abc123'),
        id: operation.operationId,
        dollars: (operation.parameters ?? []).some((p) => p.in === 'query' && p.name === 'dollar_view'),
      });
    }
  }
  return found;
}

describe('the Dollar View allowlist', () => {
  it('is exactly the operations that declare dollar_view in services/api/openapi.json', () => {
    const all = operations();
    const declared = all.filter((op) => op.dollars);
    expect(declared).toHaveLength(18);
    expect(new Set(DOLLAR_REQUESTS.map((entry) => entry.operation))).toEqual(new Set(declared.map((op) => op.id)));
    for (const op of all) expect([op.method, op.sample, isDollarRequest(op.method, op.sample)]).toEqual([op.method, op.sample, op.dollars]);
  });

  it('never matches the summary, the analytics, line history or the profile', () => {
    for (const path of ['/v1/bets/summary', '/v1/bets/analytics', '/v1/events/x/line-history', '/v1/me/profile', '/v1/flags', '/v1/me']) {
      expect([path, isDollarRequest('GET', path)]).toEqual([path, false]);
    }
    expect(isDollarRequest('GET', '/v1/value?league=nba')).toBe(true);
  });

  it('adds the parameter to a URL with or without a query', () => {
    expect(withDollarView('/v1/value')).toBe('/v1/value?dollar_view=true');
    expect(withDollarView('/v1/value?league=nba')).toBe('/v1/value?league=nba&dollar_view=true');
  });
});

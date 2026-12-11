/** Test helpers for the synced profile (P0.4): an in-memory fake of the API's profile routes. */
import type { Entitlements, Profile, ProfileOptions } from '@/api/types';
import { installFetch, jsonResponse } from '@/test/api';

export const NOTHING_SET: Profile = {
  version: 0,
  updated_at: null,
  state: 'unknown',
  books_held: [],
  odds_format: null,
  unit_size: null,
  display_mode: 'standard',
  quiet: { on: false, source: null, since: null, until: null },
  plan_mode: 'off',
};

/** An API price. Its implied probability is deliberately not 1 / decimal, so a client that converted would show it. */
export const PRICE = { american: -110, decimal: 1.9091, fractional: '10/11', implied_probability: 0.5 };

/** The options route's answer, with fictional sportsbooks and three of the 51 states. */
export const OPTIONS: ProfileOptions = {
  states: [
    { code: 'NV', name: 'Nevada' },
    { code: 'NJ', name: 'New Jersey' },
    { code: 'PA', name: 'Pennsylvania' },
  ],
  unknown_state: 'unknown',
  books: [
    { key: 'northline', name: 'Northline' },
    { key: 'summit', name: 'Summit' },
    { key: 'kestrel', name: 'Kestrel' },
  ],
  odds_formats: ['american', 'decimal', 'implied_probability'],
  display_modes: ['standard'],
  max_books_held: 20,
  max_unit_size: 1000000,
  data_mode: 'synthetic',
};

/** An entitlements document that allows Dollar View (F06), the only feature the profile panel asks about. */
export const DOLLAR_VIEW_ALLOWED = {
  plan: 'free',
  enforced: false,
  features: { dollar_view: { enabled: true, limit: null } },
} as unknown as Entitlements;

/**
 * One profile document and the two routes that read and change it, answered like the API: PATCH changes only the
 * fields sent and moves the version only when something changed.
 */
export function fakeServer(start: Profile = NOTHING_SET) {
  const { fetchMock, sent } = installFetch();
  // `failNext` answers the next profile request; `failing` answers every one while it is set.
  const server = {
    doc: start,
    failNext: null as null | (() => unknown),
    failing: null as null | (() => unknown),
    entitlements: DOLLAR_VIEW_ALLOWED,
  };
  fetchMock.mockImplementation(async (url: string, init: { method: string; body?: string }) => {
    const path = String(url).replace('http://localhost:8000', '');
    if (path === '/v1/me/profile/options' && init.method === 'GET') return jsonResponse(OPTIONS);
    if (path === '/v1/me/entitlements' && init.method === 'GET') return jsonResponse(server.entitlements);
    if (path !== '/v1/me/profile') throw new Error(`Unexpected request: ${init.method} ${path}`);
    if (server.failing) return server.failing();
    if (server.failNext) {
      const fail = server.failNext;
      server.failNext = null;
      return fail();
    }
    if (init.method === 'PATCH') {
      const change = JSON.parse(init.body ?? '{}') as Partial<Profile>;
      const changed = Object.entries(change).some(([key, value]) => JSON.stringify(server.doc[key as keyof Profile]) !== JSON.stringify(value));
      if (changed) server.doc = { ...server.doc, ...change, version: server.doc.version + 1, updated_at: '2026-03-14T19:30:00Z' };
    }
    return jsonResponse(server.doc);
  });
  const profileCalls = (method: string) => sent().filter((r) => r.path === '/v1/me/profile' && r.method === method);
  return { server, fetchMock, sent, profileCalls };
}


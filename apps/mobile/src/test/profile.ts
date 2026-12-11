/** Test helpers for the synced profile (P0.4): an in-memory fake of the API's profile routes. */
import { createElement, type ReactNode } from 'react';

import type { Entitlements, Profile, ProfileOptions } from '@/api/types';
import { ProfileContext, type ProfileValue } from '@/providers/profile';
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
export function fakeServer(start: Profile = NOTHING_SET, extra: { options?: ProfileOptions; entitlements?: unknown } = {}) {
  const { fetchMock, sent } = installFetch();
  // `failNext` answers the next profile request; `failing` answers every one while it is set.
  const server = {
    doc: start,
    failNext: null as null | (() => unknown),
    failing: null as null | (() => unknown),
    // F08: a test may pass its own entitlements document (Clear Mode allowed or not), or `null` for a read that fails.
    entitlements: (extra.entitlements === undefined ? DOLLAR_VIEW_ALLOWED : extra.entitlements) as Entitlements | null,
  };
  fetchMock.mockImplementation(async (url: string, init: { method: string; body?: string }) => {
    const path = String(url).replace('http://localhost:8000', '');
    if (path === '/v1/me/profile/options' && init.method === 'GET') return jsonResponse(extra.options ?? OPTIONS);
    if (path === '/v1/me/entitlements' && init.method === 'GET') {
      if (server.entitlements === null) throw new Error('The entitlements read fails');
      return jsonResponse(server.entitlements);
    }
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

/** F08: the options while Clear Mode is available, and entitlements documents that say yes and no to it. */
export const CLEAR_OPTIONS: ProfileOptions = { ...OPTIONS, display_modes: ['standard', 'clear'] };
export const CLEAR_ENTITLED = { plan: 'free', features: { clear_mode: { enabled: true, limit: null } } };
export const CLEAR_NOT_ENTITLED = { plan: 'free', features: { clear_mode: { enabled: false, limit: null } } };

/** F08: a document in Clear Mode, as the server answers it while Clear Mode is available. */
export const CLEAR_PROFILE: Profile = { ...NOTHING_SET, version: 3, updated_at: '2026-03-14T19:30:00Z', state: 'NV', display_mode: 'clear' };

/** F08: a profile value for screens that only read it (`useTheme`, `useClearMode`), without the provider's requests. */
export function fakeProfile(profile: Profile | null, overrides: Partial<ProfileValue> = {}): ProfileValue {
  return {
    active: profile !== null,
    status: profile ? 'ready' : 'off',
    profile,
    update: jest.fn(),
    reload: jest.fn(),
    saveError: null,
    // F06's field of the profile value, as the provider derives it from the document.
    dollarView: profile?.dollar_view === true,
    ...overrides,
  };
}

export function WithProfile({ value, children }: { value: ProfileValue; children: ReactNode }) {
  return createElement(ProfileContext, { value }, children);
}

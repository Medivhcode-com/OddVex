/** Test helpers for Quiet Mode (F11): fixed provider values, the API's answers, and screen modules replaced by stubs. */
import type { ReactNode } from 'react';
import { Text } from 'react-native';

import type { QuietMode } from '@/api/types';
import { QuietContextForTests, type QuietValue } from '@/providers/quiet';

export const QUIET_OFF: QuietMode = { on: false, source: null, since: null, until: null, own_break: false, plan_break: false };
export const QUIET_OWN: QuietMode = { on: true, source: 'user', since: '2026-03-14T19:30:00Z', until: null, own_break: true, plan_break: false };
export const QUIET_PLAN: QuietMode = {
  on: true,
  source: 'plan',
  since: '2026-03-14T00:00:00Z',
  until: '2026-03-19T00:00:00Z',
  own_break: false,
  plan_break: true,
};

/** A Quiet Mode provider value. `ready` with the answer given; pass `status` for the others. */
export function quietValue(quiet: QuietMode | null, overrides: Partial<QuietValue> = {}): QuietValue {
  const status = overrides.status ?? (quiet ? 'ready' : 'off');
  return { active: status !== 'off', status, quiet, reload: jest.fn(), apply: jest.fn(), ...overrides };
}

export function WithQuiet({ value, children }: { value: QuietValue; children: ReactNode }) {
  return <QuietContextForTests value={value}>{children}</QuietContextForTests>;
}

/**
 * A screen module with every export named `...Screen` replaced by a stub that renders its own name (testID
 * `screen-<Name>`). Other exports (helpers a route uses) are kept. For `jest.mock(path, () => stubScreens(...))`.
 */
export function stubScreens(actual: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = { ...actual };
  for (const name of Object.keys(actual)) {
    if (!/Screen$/.test(name) || typeof actual[name] !== 'function') continue;
    const Stub = () => <Text testID={`screen-${name}`}>{name}</Text>;
    Stub.displayName = `Stub${name}`;
    out[name] = Stub;
  }
  return out;
}

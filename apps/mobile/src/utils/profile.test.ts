import type { Profile } from '@/api/types';
import { NOTHING_SET } from '@/test/profile';
import { accountOddsFormat, narrowFormat, newerProfile, normaliseProfile, withBook, withPending } from '@/utils/profile';

const at = (version: number, extra: Partial<Profile> = {}): Profile => ({ ...NOTHING_SET, version, ...extra });

describe('newerProfile', () => {
  it.each([
    ['nothing held', null, at(1), 'incoming'],
    ['a higher version', at(1), at(2), 'incoming'],
    ['a lower version (an answer that arrived late)', at(3), at(2), 'held'],
    // Same version, same stored row: the later answer is the fresher one.
    ['the same version after a quiet ended', at(4, { quiet: { on: true, source: 'plan', since: 'x', until: 'y' } }), at(4), 'incoming'],
    ['the same version after the provider dropped a book', at(4, { books_held: ['a', 'gone'] }), at(4, { books_held: ['a'] }), 'incoming'],
  ] as const)('keeps the right document for %s', (_, held, incoming, kept) => {
    expect(newerProfile(held, incoming)).toBe(kept === 'held' ? held : incoming);
  });
});

describe('accountOddsFormat', () => {
  it('is null until a format is chosen, whatever the version', () => {
    expect(accountOddsFormat(null)).toBeNull();
    expect(accountOddsFormat(at(0))).toBeNull();
    expect(accountOddsFormat(at(1, { state: 'PA' }))).toBeNull();
    expect(accountOddsFormat(at(6, { plan_mode: 'on', quiet: { on: true, source: 'plan', since: 'x', until: null } }))).toBeNull();
    expect(accountOddsFormat({ ...at(2), odds_format: 'fractional' } as unknown as Profile)).toBeNull();
  });
  it("is the account's format once one is chosen", () => {
    expect(accountOddsFormat(at(1, { odds_format: 'american' }))).toBe('american');
    expect(accountOddsFormat(at(3, { odds_format: 'implied_probability' }))).toBe('implied_probability');
  });
});

describe('normaliseProfile', () => {
  it('keeps Clear Mode (F08), which the server answers only while it is available', () => {
    expect(normaliseProfile(at(3, { display_mode: 'clear' })).display_mode).toBe('clear');
  });
  it('reads a value a later build added as the default', () => {
    const later = { ...at(2), odds_format: 'fractional', display_mode: 'large_print', plan_mode: 'paused' } as unknown as Profile;
    expect(normaliseProfile(later)).toEqual({ ...at(2), odds_format: null, display_mode: 'standard', plan_mode: 'off' });
  });
  it('keeps every value this build knows, quiet and plan state included', () => {
    const doc = at(5, { odds_format: 'implied_probability', plan_mode: 'on', quiet: { on: true, source: 'user', since: 's', until: null } });
    expect(normaliseProfile(doc)).toEqual(doc);
  });
});

describe('narrowFormat', () => {
  it('reads implied % as American only while the flag is off', () => {
    expect(narrowFormat('implied_probability', false)).toBe('american');
    expect(narrowFormat('implied_probability', true)).toBe('implied_probability');
    expect(narrowFormat('decimal', false)).toBe('decimal');
  });
});

describe('withPending and withBook', () => {
  it('lays changes on their way over the server document, field by field', () => {
    expect(withPending(at(3, { state: 'NJ', unit_size: 5 }), { unit_size: null })).toEqual(at(3, { state: 'NJ', unit_size: null }));
  });
  it('adds or removes one book and keeps the others', () => {
    expect(withBook(['northline', 'kestrel'], 'summit', true)).toEqual(['northline', 'kestrel', 'summit']);
    expect(withBook(['northline', 'kestrel'], 'northline', false)).toEqual(['kestrel']);
    expect(withBook(['northline'], 'northline', true)).toEqual(['northline']);
  });
});

import { consensusTime, dollarLines, type Dollars } from '@/utils/dollars';

const BASE: Dollars = {
  risked: 100,
  won: 90.91,
  fair_won: 95.74,
  cost: 2.47,
  fair_probability: 0.51087,
  fair_books: 2,
  fair_basis: 'consensus',
  fair_as_of: '2026-03-14T23:30:00Z',
  cannot_price: null,
};

describe('Dollar View words', () => {
  it('prints only the time of a consensus estimate from today in ET', () => {
    expect(consensusTime('2026-01-14T23:30:00Z', new Date('2026-01-14T23:45:00Z'))).toBe('6:30 PM ET');
    // 02:00 UTC on the 15th is still the 14th in ET.
    expect(consensusTime('2026-01-14T23:30:00Z', new Date('2026-01-15T02:00:00Z'))).toBe('6:30 PM ET');
  });

  it('dates an estimate that is not from today in ET, with the year when it is not this year', () => {
    expect(consensusTime('2026-01-14T23:30:00Z', new Date('2026-01-15T05:00:00Z'))).toBe('Jan 14, 6:30 PM ET');
    expect(consensusTime('2025-12-31T23:30:00Z', new Date('2026-01-14T15:00:00Z'))).toBe('Dec 31, 2025, 6:30 PM ET');
  });

  it('prints no consensus line for a consensus of no books', () => {
    const none = dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, fair_books: 0, cannot_price: 'thin_consensus' });
    expect(none.basis).toBeNull();
    expect(none.cost).toBe('Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.');
  });

  it('does not label a consensus of 1 book as the fair price', () => {
    const thin = dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, fair_books: 1, cannot_price: 'thin_consensus' });
    expect(thin.basis).toBeNull();
    expect(thin.cost).toBe('Cannot price the cost: fewer than 2 sportsbooks in the consensus estimate.');
    expect(dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, cannot_price: 'not_compared' }).basis).toMatch(/^Fair price: consensus estimate of 2 books/);
  });

  it('does not claim exactly no cost for an amount under half a cent', () => {
    expect(dollarLines({ ...BASE, cost: 0 }).cost).toBe('Expected cost under 1 cent per $100 against the consensus estimate');
  });

  it('says what Dollar View does not do for a tracked bet, without claiming no consensus exists', () => {
    const kept = dollarLines({ ...BASE, fair_won: null, cost: null, fair_probability: null, fair_books: null, fair_basis: null, fair_as_of: null, cannot_price: 'not_kept' });
    expect(kept.cost).toBe('Cannot price the cost: Dollar View does not compare a tracked bet with a placement-time consensus.');
  });
});

import type { BetTagQuery } from '@/api/client';
import { betTagKey, betTagQuery } from '@/utils/bet-tags';

describe('betTagQuery', () => {
  it('adds nothing while tags are off, whatever tag was picked', () => {
    expect(betTagQuery(false, null)).toEqual({});
    expect(betTagQuery(false, 'tag_boost')).toEqual({});
  });

  it("asks for each bet's tags, and for one tag when one is picked", () => {
    expect(betTagQuery(true, null)).toEqual({ include_tags: true });
    expect(betTagQuery(true, 'tag_boost')).toEqual({ include_tags: true, tag: 'tag_boost' });
  });
});

describe('betTagKey', () => {
  it('is empty while tags are off, so the keys stay those of the release before', () => {
    expect(betTagKey(betTagQuery(false, 'tag_boost'))).toBe('');
  });

  it('names every read apart, so one filter is never shown for another', () => {
    const queries: BetTagQuery[] = [{}, { include_tags: true }, { include_tags: true, tag: 'tag_boost' }, { include_tags: true, tag: 'tag_hunch' }];
    expect(queries.map(betTagKey)).toEqual(['', ':tags', ':tags:tag_boost', ':tags:tag_hunch']);
  });
});

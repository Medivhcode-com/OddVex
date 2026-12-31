import { act, renderHook, waitFor } from '@testing-library/react-native';

import { setAuthToken, type BetTagQuery } from '@/api/client';
import type { Bet } from '@/api/types';
import { useSettledBets } from '@/hooks/use-settled-bets';
import { installFetch, jsonResponse } from '@/test/api';
import { wonBet } from '@/test/fixtures';

const FIRST = 'a'.repeat(32);
const SECOND = 'b'.repeat(32);
const PAGE = '/v1/bets?status=settled&limit=50&offset=0';

function bets(prefix: string, count: number): Bet[] {
  return Array.from({ length: count }, (_, index) => ({ ...wonBet, id: `${prefix}_${index + 1}` }));
}

type Waiting = { path: string; token: string | undefined; answer: (bets: Bet[]) => void };

let held: Waiting[] = [];

/** Every request waits until the test answers it, even after it was aborted: the late answer is the point. */
function holdRequests(): Waiting[] {
  const { fetchMock } = installFetch();
  const waiting: Waiting[] = (held = []);
  fetchMock.mockImplementation(
    (url: string, init: { headers: Record<string, string> }) =>
      new Promise((resolve) => {
        waiting.push({
          path: String(url).replace('http://localhost:8000', ''),
          token: init.headers.authorization,
          answer: (answered) => resolve(jsonResponse(answered)),
        });
      }),
  );
  return waiting;
}

afterEach(async () => {
  // Only an answer stops the client's own timeout, so nothing is left waiting for one.
  await act(async () => held.forEach((request) => request.answer([])));
  held = [];
  setAuthToken(null);
  jest.restoreAllMocks();
});

describe('useSettledBets', () => {
  it("drops the earlier account's late answer once another account is signed in", async () => {
    const waiting = holdRequests();
    setAuthToken('token-first');
    // The same tags for both accounts: only the account tells the two reads apart.
    const { result, rerender } = await renderHook(({ userId }: { userId: string }) => useSettledBets(userId, 0, { include_tags: true }), {
      initialProps: { userId: FIRST },
    });
    await waitFor(() => expect(waiting).toHaveLength(1));

    setAuthToken('token-second');
    await rerender({ userId: SECOND });
    await waitFor(() => expect(waiting).toHaveLength(2));
    expect(waiting).toMatchObject([
      { path: `${PAGE}&include_tags=true`, token: 'Bearer token-first' },
      { path: `${PAGE}&include_tags=true`, token: 'Bearer token-second' },
    ]);

    await act(async () => waiting[0].answer(bets('first', 2)));
    expect(result.current.status).toBe('loading');
    expect(result.current.bets).toEqual([]);

    await act(async () => waiting[1].answer(bets('second', 1)));
    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.bets.map((bet) => bet.id)).toEqual(['second_1']);
  });

  it("shows none of the earlier account's bets while the next account's are on their way", async () => {
    const waiting = holdRequests();
    setAuthToken('token-first');
    const { result, rerender } = await renderHook(({ userId }: { userId: string }) => useSettledBets(userId, 0, { include_tags: true }), {
      initialProps: { userId: FIRST },
    });
    await waitFor(() => expect(waiting).toHaveLength(1));
    await act(async () => waiting[0].answer(bets('first', 2)));
    await waitFor(() => expect(result.current.bets.map((bet) => bet.id)).toEqual(['first_1', 'first_2']));

    setAuthToken('token-second');
    await rerender({ userId: SECOND });
    expect(result.current.status).toBe('loading');
    expect(result.current.bets).toEqual([]);
    expect(result.current.hasMore).toBe(false);

    await waitFor(() => expect(waiting).toHaveLength(2));
    await act(async () => waiting[1].answer(bets('second', 1)));
    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.bets.map((bet) => bet.id)).toEqual(['second_1']);
  });

  it("never shows one tag's bets under another tag or under every bet", async () => {
    const waiting = holdRequests();
    setAuthToken('token-first');
    const { result, rerender } = await renderHook(({ tags }: { tags: BetTagQuery }) => useSettledBets(FIRST, 0, tags), {
      initialProps: { tags: { include_tags: true, tag: 'tag_one' } as BetTagQuery },
    });
    await waitFor(() => expect(waiting).toHaveLength(1));
    await rerender({ tags: { include_tags: true, tag: 'tag_two' } });
    await waitFor(() => expect(waiting).toHaveLength(2));
    expect(waiting.map((request) => request.path)).toEqual([
      `${PAGE}&include_tags=true&tag=tag_one`,
      `${PAGE}&include_tags=true&tag=tag_two`,
    ]);

    await act(async () => waiting[0].answer(bets('one', 1)));
    expect(result.current.bets).toEqual([]);
    await act(async () => waiting[1].answer(bets('two', 1)));
    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.bets.map((bet) => bet.id)).toEqual(['two_1']);

    await rerender({ tags: { include_tags: true } });
    expect(result.current.status).toBe('loading');
    expect(result.current.bets).toEqual([]);
  });

  it("does not add an earlier account's \"Show more\" page to the next account's list", async () => {
    const waiting = holdRequests();
    setAuthToken('token-first');
    const { result, rerender } = await renderHook(({ userId }: { userId: string }) => useSettledBets(userId, 0, { include_tags: true }), {
      initialProps: { userId: FIRST },
    });
    await waitFor(() => expect(waiting).toHaveLength(1));
    await act(async () => waiting[0].answer(bets('first', 50)));
    await waitFor(() => expect(result.current.hasMore).toBe(true));
    await act(async () => result.current.showMore());
    await waitFor(() => expect(waiting).toHaveLength(2));
    expect(waiting[1]).toMatchObject({
      path: '/v1/bets?status=settled&limit=50&offset=50&include_tags=true',
      token: 'Bearer token-first',
    });

    setAuthToken('token-second');
    await rerender({ userId: SECOND });
    await waitFor(() => expect(waiting).toHaveLength(3));
    await act(async () => waiting[2].answer(bets('second', 1)));
    await waitFor(() => expect(result.current.status).toBe('ready'));
    await act(async () => waiting[1].answer(bets('late', 50)));
    expect(result.current.bets.map((bet) => bet.id)).toEqual(['second_1']);
    expect(result.current.moreError).toBeUndefined();
  });
});

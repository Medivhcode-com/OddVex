import { fireEvent, render, screen } from '@testing-library/react-native';

import { setAuthToken } from '@/api/client';
import type { SyncInbox, SyncInboxBet, SyncInboxResolutionPage } from '@/api/types';
import { betLine, formatInboxRange, openLine, resolutionLabel, shownNote, SyncInboxScreen } from '@/screens/sync-inbox';
import { errorResponse, installFetch, jsonResponse, serveRoutes } from '@/test/api';
import { WithFlags } from '@/test/flags';
import { fakeSession, WithSession } from '@/test/session';

const INBOX = 'GET /v1/sync/inbox?limit=200';
const HISTORY = 'GET /v1/sync/inbox/resolutions?limit=50';
const ENTITLEMENTS = 'GET /v1/me/entitlements';
const allowed = (enabled: boolean) => ({ plan: 'free', preview: true, features: { sync_inbox: { enabled, limit: null } } });

const sourceBet: SyncInboxBet = {
  bet_id: null,
  external_bet_id: 'fx-grade-0001',
  origin: 'source',
  sportsbook: 'Lanternfish Sportsbook (synthetic)',
  placed_at: '2026-01-10T01:00:00Z',
  settled_at: '2026-01-10T05:00:00Z',
  status: 'settled',
  result: 'won',
  settled_by: null,
  stake: 25,
  payout: 47.73,
  profit: null,
  leg_count: 1,
  first_selection: 'Frostholm Glaciers -1.5',
};
const oddvexBet: SyncInboxBet = { ...sourceBet, bet_id: 'bet_1', origin: 'sync', result: 'lost', payout: 0, profit: -25, settled_by: 'user' };
const side = (summary: string, bets: SyncInboxBet[] = []) => ({ summary, as_of: null, bets });

const inbox: SyncInbox = {
  accounts: [
    {
      connection_id: 'conn_1',
      label: 'Lanternfish test account',
      provider_name: 'Inbox fixture account (synthetic)',
      is_mock: true,
      last_synced_at: '2026-03-14T19:30:00Z',
      bet_count: 6,
      compared_bets: 5,
      source_open_bets: 1,
      comparison_note:
        "6 imported bets from this account, 5 compared with what the source sent. 1 of them is still open at the source, so there is no result to compare yet; it is compared if an import from this account brings the source's result.",
      imports_succeeded: 2,
      imports_failed: 0,
      coverage_state: 'checked',
      unchecked_until: null,
      coverage: [
        { from_date: '2026-01-29', to_date: '2026-02-14' },
        { from_date: '2026-01-05', to_date: '2026-01-24' },
      ],
      coverage_total: 2,
      coverage_note: 'Every import from this account recorded its dates.',
      last_run: null,
    },
  ],
  imported_bets: 6,
  compared_bets: 5,
  source_open_bets: 1,
  awaiting_bets: 0,
  kept_bets: 0,
  kept_compared_bets: 0,
  summary:
    "The inbox compared 5 of your 6 imported bets with what the source sent. 1 of them is still open at the source, so there is no result to compare yet; it is compared if an import from its account brings the source's result.",
  counts: { gap: 1, duplicate: 1, grading: 1 },
  total: 3,
  limit: 200,
  offset: 0,
  exceptions: [
    {
      id: 'gap_0',
      kind: 'gap',
      title: 'Dates not imported',
      connection_id: 'conn_1',
      connection_label: 'Lanternfish test account',
      dates: { from_date: '2026-01-25', to_date: '2026-01-28' },
      source: side('No import from this account covered these dates.'),
      oddvex: side('OddVex holds no bets from this account placed on these dates.'),
      actions: ['dismiss'],
      correction_text: null,
      dismiss_text: 'Mark these dates as checked',
    },
    {
      id: 'duplicate_0',
      kind: 'duplicate',
      title: 'Likely duplicate',
      connection_id: 'conn_1',
      connection_label: 'Lanternfish test account',
      dates: null,
      source: side('The source sent the imported bet shown here.'),
      oddvex: side(
        'These look like the same bet: the imported one and one you entered by hand have the same book, stake, price and markets, no league or event that differs, and were placed within 48 hours of each other.',
      ),
      actions: ['correct', 'dismiss'],
      correction_text: 'If they are the same bet, remove the one you entered by hand. The imported bet stays. You can undo this.',
      dismiss_text: 'These are different bets',
    },
    {
      id: 'grading_0',
      kind: 'grading',
      title: 'Grading disagreement',
      connection_id: 'conn_1',
      connection_label: 'Lanternfish test account',
      dates: null,
      source: side('The source recorded this bet as won, payout $47.73.', [sourceBet]),
      oddvex: side('Your OddVex record says lost, payout $0.00.', [oddvexBet]),
      actions: ['correct', 'dismiss'],
      correction_text: 'Record this bet as the source did: won, payout $47.73. You can undo this.',
      dismiss_text: 'Keep my record as it is',
    },
  ],
};
const noHistory: SyncInboxResolutionPage = { items: [], total: 0, limit: 50, offset: 0 };

async function mount(flags: Record<string, boolean> = { sync_inbox: true }) {
  await render(
    <WithFlags flags={flags}>
      <WithSession value={fakeSession()}>
        <SyncInboxScreen />
      </WithSession>
    </WithFlags>,
  );
}

beforeEach(() => setAuthToken('token-1'));
afterEach(() => setAuthToken(null));

describe('helpers', () => {
  it('writes dates and bets out in words, with no arithmetic', () => {
    expect(formatInboxRange({ from_date: '2026-01-25', to_date: '2026-01-28' })).toBe('Jan 25, 2026 to Jan 28, 2026');
    expect(betLine(sourceBet)).toBe('Sent by the source · Won · stake $25.00 · payout $47.73');
    expect(betLine(oddvexBet)).toBe('Imported · Lost · stake $25.00 · payout $0.00 · profit −$25.00');
    expect(resolutionLabel({ action: 'correct', kind: 'duplicate' })).toBe('Removed the bet entered by hand');
    expect(resolutionLabel({ action: 'dismiss', kind: 'grading' })).toBe('Kept your record as it was');
  });

  it("says how many are open from the API's figures, and when the screen shows only some", () => {
    expect(openLine(inbox)).toBe('3 open: 1 with dates not imported, 1 likely duplicate, 1 grading disagreement');
    expect(openLine({ total: 5, counts: { gap: 0, duplicate: 2, grading: 3 } })).toBe('5 open: 0 with dates not imported, 2 likely duplicates, 3 grading disagreements');
    expect(shownNote(inbox)).toBeNull();
    expect(shownNote({ total: 250, exceptions: inbox.exceptions })).toBe('Showing the first 3 of 250. Handle these to see the rest.');
  });
});

describe('SyncInboxScreen', () => {
  it('says it is not available and makes no call while the flag is off', async () => {
    const { fetchMock } = installFetch();
    await mount({});
    expect(screen.getByText('The sync inbox is not available.')).toBeOnTheScreen();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('shows the accounts and each kind with what both sides recorded', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { [ENTITLEMENTS]: allowed(true), [INBOX]: inbox, [HISTORY]: noHistory });
    await mount();
    expect(await screen.findByText('Dates not imported: Jan 25, 2026 to Jan 28, 2026')).toBeOnTheScreen();
    expect(screen.getByText('Dates imported: Jan 29, 2026 to Feb 14, 2026; Jan 5, 2026 to Jan 24, 2026')).toBeOnTheScreen();
    expect(screen.getByText('Likely duplicate')).toBeOnTheScreen();
    expect(screen.getByText('The source recorded this bet as won, payout $47.73.')).toBeOnTheScreen();
    expect(screen.getByText('Your OddVex record says lost, payout $0.00.')).toBeOnTheScreen();
    expect(screen.getAllByText('Source recorded')).toHaveLength(3);
    expect(screen.getByText('Nothing yet.')).toBeOnTheScreen();
    // The account's comparison sentence is the API's, as sent.
    expect(screen.getByText(`${inbox.accounts[0]!.comparison_note} 2 imports finished.`)).toBeOnTheScreen();
    expect(screen.getByText('3 open: 1 with dates not imported, 1 likely duplicate, 1 grading disagreement')).toBeOnTheScreen();
    expect(screen.queryByText(/^Showing the first/)).toBeNull();
  });

  it('says when it shows only the first exceptions of more that are open', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [ENTITLEMENTS]: allowed(true),
      [INBOX]: { ...inbox, counts: { gap: 1, duplicate: 1, grading: 248 }, total: 250 },
      [HISTORY]: noHistory,
    });
    await mount();
    expect(await screen.findByText('Showing the first 3 of 250. Handle these to see the rest.')).toBeOnTheScreen();
    expect(screen.getByText('250 open: 1 with dates not imported, 1 likely duplicate, 248 grading disagreements')).toBeOnTheScreen();
  });

  it('asks for confirmation, then sends the correction', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, {
      [ENTITLEMENTS]: allowed(true),
      [INBOX]: inbox,
      [HISTORY]: noHistory,
      'POST /v1/sync/inbox/exceptions/grading_0/correct': () => jsonResponse({ kind: 'grading', action: 'correct' }, 201),
    });
    await mount();
    await fireEvent.press(await screen.findByRole('button', { name: 'Correct my record: Grading disagreement' }));
    expect(screen.getByText('Record this bet as the source did: won, payout $47.73. You can undo this.')).toBeOnTheScreen();
    expect(sent().some((r) => r.method === 'POST')).toBe(false);
    await fireEvent.press(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('Recorded as the source did. You can undo it in History.')).toBeOnTheScreen();
    expect(sent().filter((r) => r.method === 'POST').map((r) => r.path)).toEqual(['/v1/sync/inbox/exceptions/grading_0/correct']);
  });

  it("shows the API's reason when a correction is refused", async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [ENTITLEMENTS]: allowed(true),
      [INBOX]: inbox,
      [HISTORY]: noHistory,
      'POST /v1/sync/inbox/exceptions/grading_0/correct': () => errorResponse(409, 'cannot_correct', 'The source records a different stake. Edit this bet by hand.'),
    });
    await mount();
    await fireEvent.press(await screen.findByRole('button', { name: 'Correct my record: Grading disagreement' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('The source records a different stake. Edit this bet by hand.')).toBeOnTheScreen();
  });

  it("shows the API's sentence about what it could compare when nothing is found, never a match it did not check", async () => {
    const summary =
      'The inbox compared none of your 6 imported bets with what the source sent. OddVex holds no copy of what the source sent for all 6 of them (for example, bets imported while the inbox was off); they are compared if an import from their account brings them in again.';
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [ENTITLEMENTS]: allowed(true),
      [INBOX]: { ...inbox, exceptions: [], counts: { gap: 0, duplicate: 0, grading: 0 }, total: 0, compared_bets: 0, summary },
      [HISTORY]: noHistory,
    });
    await mount();
    expect(await screen.findByText('Nothing found')).toBeOnTheScreen();
    expect(screen.getByText(summary)).toBeOnTheScreen();
    expect(screen.queryByText(/match your record/)).toBeNull();
  });

  it('says what a dismissal kept, not that it was checked', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, {
      [ENTITLEMENTS]: allowed(true),
      [INBOX]: inbox,
      [HISTORY]: noHistory,
      'POST /v1/sync/inbox/exceptions/duplicate_0/dismiss': () => jsonResponse({ kind: 'duplicate', action: 'dismiss' }, 201),
    });
    await mount();
    await fireEvent.press(await screen.findByRole('button', { name: 'These are different bets' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('Kept both bets. You can undo it in History.')).toBeOnTheScreen();
  });

  it('asks the server whether the account may use it, and reads nothing else when it may not', async () => {
    const { fetchMock, sent } = installFetch();
    serveRoutes(fetchMock, { [ENTITLEMENTS]: allowed(false), [INBOX]: inbox, [HISTORY]: noHistory });
    await mount();
    expect(await screen.findByText('The sync inbox is not available on your account.')).toBeOnTheScreen();
    expect(sent().map((r) => r.path)).toEqual(['/v1/me/entitlements']);
  });

  it('offers a retry when the inbox cannot be loaded', async () => {
    const { fetchMock } = installFetch();
    serveRoutes(fetchMock, { [ENTITLEMENTS]: allowed(true), [INBOX]: () => errorResponse(500, 'internal', 'Something went wrong'), [HISTORY]: noHistory });
    await mount();
    expect(await screen.findByRole('button', { name: /try again/i })).toBeOnTheScreen();
  });
});

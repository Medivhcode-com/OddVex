import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import {
  correctInboxException,
  describeError,
  dismissInboxException,
  getEntitlements,
  getInboxResolutions,
  getSyncInbox,
  revertInboxResolution,
} from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { SyncInbox, SyncInboxAccount, SyncInboxBet, SyncInboxException, SyncInboxResolution } from '@/api/types';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards } from '@/components/states';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlag } from '@/providers/flags';
import { openLogin, useSession } from '@/providers/session';
import { space } from '@/theme';
import { formatMoney } from '@/utils/format';

/**
 * Sync inbox (F02): which dates each sync account imported, and where the source and the OddVex record differ.
 * The API writes every sentence and sends every figure as stored; this screen does no arithmetic.
 */

/** A UTC calendar date as it is ("Jan 25, 2026"), never shifted into the device's zone. */
export function formatInboxDate(isoDate: string): string {
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${isoDate}T00:00:00Z`));
}

export function formatInboxRange(range: { from_date: string; to_date: string }): string {
  return range.from_date === range.to_date ? formatInboxDate(range.from_date) : `${formatInboxDate(range.from_date)} to ${formatInboxDate(range.to_date)}`;
}

const RESULT: Record<string, string> = { won: 'Won', lost: 'Lost', push: 'Push', void: 'Void', half_won: 'Half won', half_lost: 'Half lost', cashout: 'Cashed out' };
const ORIGIN: Record<SyncInboxBet['origin'], string> = { source: 'Sent by the source', sync: 'Imported', manual: 'Entered by hand' };

/** One bet in words: "Imported · Won · stake $25.00 · payout $43.52 · profit +$18.52". */
export function betLine(bet: SyncInboxBet): string {
  const state = bet.status === 'settled' ? (bet.result ? (RESULT[bet.result] ?? bet.result) : 'Settled') : 'Pending';
  const parts = [ORIGIN[bet.origin], state, `stake ${formatMoney(bet.stake)}`];
  parts.push(bet.payout === null || bet.payout === undefined ? 'no payout recorded' : `payout ${formatMoney(bet.payout)}`);
  if (bet.origin !== 'source' && bet.profit !== null && bet.profit !== undefined) parts.push(`profit ${formatMoney(bet.profit, { signed: true })}`);
  return parts.join(' · ');
}

/**
 * "3 open: 1 with dates not imported, 1 likely duplicate, 1 grading disagreement". The figures are the API's (`total`
 * is every open exception, as no kind is asked for); nothing is added up here.
 */
export function openLine(inbox: Pick<SyncInbox, 'total' | 'counts'>): string {
  const { gap, duplicate, grading } = inbox.counts;
  return `${inbox.total} open: ${gap} with dates not imported, ${duplicate} likely ${duplicate === 1 ? 'duplicate' : 'duplicates'}, ${grading} grading ${grading === 1 ? 'disagreement' : 'disagreements'}`;
}

/** When the screen holds fewer exceptions than are open: "Showing the first 200 of 250. Handle these to see the rest." */
export function shownNote(inbox: Pick<SyncInbox, 'total' | 'exceptions'>): string | null {
  return inbox.total > inbox.exceptions.length ? `Showing the first ${inbox.exceptions.length} of ${inbox.total}. Handle these to see the rest.` : null;
}

const DISMISSED: Record<SyncInboxException['kind'], string> = {
  gap: 'Marked as checked',
  duplicate: 'Kept both bets',
  grading: 'Kept your record as it was',
};

/** What a history entry did, in words that fit its kind and action. */
export function resolutionLabel(item: Pick<SyncInboxResolution, 'action' | 'kind'>): string {
  if (item.action === 'dismiss') return DISMISSED[item.kind];
  return item.kind === 'duplicate' ? 'Removed the bet entered by hand' : 'Recorded as the source did';
}

/** What was just saved, from the entry the API returned: "Kept both bets. You can undo it in History." */
export function outcomeMessage(saved: Pick<SyncInboxResolution, 'action' | 'kind'>): string {
  return `${resolutionLabel(saved)}. You can undo it in History.`;
}

function Side({ heading, side }: { heading: string; side: SyncInboxException['source'] }) {
  return (
    <View style={styles.side}>
      <Txt variant="secondary" weight="semibold" accessibilityRole="header">
        {heading}
      </Txt>
      <Txt variant="secondary">{side.summary}</Txt>
      {side.bets.map((bet, index) => (
        <View key={`${bet.bet_id ?? 'source'}-${index}`} style={styles.bet}>
          <Txt variant="secondary">{bet.first_selection || 'Bet'}</Txt>
          <Txt variant="caption" tone="muted">
            {betLine(bet)}
          </Txt>
        </View>
      ))}
    </View>
  );
}

type Act = (run: () => Promise<SyncInboxResolution>, done: string | ((saved: SyncInboxResolution) => string)) => Promise<void>;

function ExceptionCard({ exception, act, busy }: { exception: SyncInboxException; act: Act; busy: boolean }) {
  const [pending, setPending] = useState<'correct' | 'dismiss' | null>(null);
  return (
    <Panel>
      <View style={styles.block}>
        <PanelHeading title={exception.dates ? `${exception.title}: ${formatInboxRange(exception.dates)}` : exception.title} description={exception.connection_label} />
        <Side heading="Source recorded" side={exception.source} />
        <Side heading="Your OddVex record" side={exception.oddvex} />
        {pending === null ? (
          <View style={styles.row}>
            {exception.actions.includes('correct') && exception.correction_text ? (
              <Button label="Correct my record" compact onPress={() => setPending('correct')} accessibilityLabel={`Correct my record: ${exception.title}`} />
            ) : null}
            {exception.actions.includes('dismiss') ? <Button label={exception.dismiss_text} variant="secondary" compact onPress={() => setPending('dismiss')} /> : null}
          </View>
        ) : (
          <View style={styles.block}>
            <Txt variant="secondary">{pending === 'correct' ? exception.correction_text : `${exception.dismiss_text}? Your bets do not change. You can undo this.`}</Txt>
            <View style={styles.row}>
              <Button
                label="Confirm"
                compact
                disabled={busy}
                onPress={() =>
                  act(() => (pending === 'correct' ? correctInboxException(exception.id) : dismissInboxException(exception.id)), outcomeMessage)
                }
              />
              <Button label="Cancel" variant="ghost" compact disabled={busy} onPress={() => setPending(null)} />
            </View>
          </View>
        )}
      </View>
    </Panel>
  );
}

function AccountRow({ account }: { account: SyncInboxAccount }) {
  return (
    <View style={styles.bet}>
      <Txt variant="secondary" weight="semibold">
        {account.label}
      </Txt>
      <Txt variant="caption" tone="muted">
        {`${account.comparison_note} ${account.imports_succeeded} ${account.imports_succeeded === 1 ? 'import' : 'imports'} finished${account.imports_failed ? `, ${account.imports_failed} failed` : ''}.`}
      </Txt>
      <Txt variant="caption">{account.coverage_note}</Txt>
      {account.coverage.length ? <Txt variant="caption">{`Dates imported: ${account.coverage.map(formatInboxRange).join('; ')}`}</Txt> : null}
    </View>
  );
}

/** The tracker's entry point asks the same question; asking it here keeps every way in consistent (the API enforces). */
function Allowed({ userId }: { userId: string }) {
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  if (entitlements.status === 'loading' && !entitlements.data) {
    return (
      <Screen>
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!mayUse(entitlements.data, 'sync_inbox')) {
    return (
      <Screen>
        <EmptyState title="Sync inbox" body="The sync inbox is not available on your account." />
      </Screen>
    );
  }
  return <SignedIn userId={userId} />;
}

function SignedIn({ userId }: { userId: string }) {
  const { revision, changed } = useSession();
  const inbox = useResource(`sync-inbox:${userId}`, getSyncInbox, revision.bets);
  const history = useResource(`sync-inbox-history:${userId}`, getInboxResolutions, revision.bets);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'accent' | 'error'; text: string } | null>(null);

  const act: Act = async (run, done) => {
    setBusy(true);
    setMessage(null);
    try {
      const saved = await run();
      setMessage({ tone: 'accent', text: typeof done === 'string' ? done : done(saved) });
      changed('bets');
    } catch (error) {
      setMessage({ tone: 'error', text: describeError(error, "That didn't work. Try again.") });
    } finally {
      setBusy(false);
    }
  };
  const reload = () => {
    inbox.reload();
    history.reload();
  };

  return (
    <Screen refreshing={inbox.refreshing} onRefresh={reload}>
      <Txt variant="secondary" tone="muted">
        Which dates your sync accounts imported, and where the source and your OddVex record differ. You confirm every change, and only your OddVex record changes.
      </Txt>
      {message ? <Notice tone={message.tone} text={message.text} /> : null}
      {inbox.status === 'loading' ? (
        <SkeletonCards label="Loading your sync inbox" />
      ) : inbox.status === 'error' || !inbox.data ? (
        <ErrorState error={inbox.error} onRetry={reload} />
      ) : (
        <>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Accounts and dates imported" description="The dates each import brought in completely." />
              {inbox.data.accounts.length === 0 ? (
                <Txt variant="secondary" tone="muted">
                  No sync account is connected.
                </Txt>
              ) : (
                inbox.data.accounts.map((account) => <AccountRow key={account.connection_id} account={account} />)
              )}
            </View>
          </Panel>
          <Txt variant="secondary" weight="semibold" accessibilityRole="header">
            Needs a look
          </Txt>
          <Txt variant="secondary" tone="muted">
            {openLine(inbox.data)}
          </Txt>
          {inbox.data.exceptions.length === 0 ? (
            <EmptyState title="Nothing found" body={inbox.data.summary} />
          ) : (
            inbox.data.exceptions.map((exception) => <ExceptionCard key={exception.id} exception={exception} act={act} busy={busy} />)
          )}
          {shownNote(inbox.data) ? (
            <Txt variant="caption" tone="muted">
              {shownNote(inbox.data)}
            </Txt>
          ) : null}
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="History" description="Each one can be undone while your bet is unchanged since." />
              {!history.data || history.data.items.length === 0 ? (
                <Txt variant="secondary" tone="muted">
                  Nothing yet.
                </Txt>
              ) : (
                history.data.items.map((item) => (
                  <View key={item.id} style={styles.bet}>
                    <Txt variant="secondary">{`${resolutionLabel(item)}: ${item.shown.title}`}</Txt>
                    {item.can_revert ? (
                      <Button
                        label="Undo"
                        variant="ghost"
                        compact
                        disabled={busy}
                        accessibilityLabel={`Undo: ${resolutionLabel(item)}: ${item.shown.title}`}
                        onPress={() => act(() => revertInboxResolution(item.id), 'Undone. The item is back as it was.')}
                      />
                    ) : (
                      <Txt variant="caption" tone="muted">
                        Undone
                      </Txt>
                    )}
                  </View>
                ))
              )}
            </View>
          </Panel>
        </>
      )}
    </Screen>
  );
}

/** `GET /v1/sync/inbox`, behind the `sync_inbox` flag: while it is off this says so and makes no call. */
export function SyncInboxScreen() {
  const on = useFlag('sync_inbox');
  const session = useSession();
  if (!on) {
    return (
      <Screen>
        <EmptyState title="Sync inbox" body="The sync inbox is not available." />
      </Screen>
    );
  }
  if (session.status === 'loading') {
    return (
      <Screen>
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!session.user) {
    return (
      <Screen>
        <EmptyState title="Log in to see your sync inbox" body="It compares the bets your sync accounts imported with your OddVex record.">
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </EmptyState>
      </Screen>
    );
  }
  return <Allowed userId={session.user.id} />;
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  side: { gap: space[2] },
  bet: { gap: space[1] },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
});

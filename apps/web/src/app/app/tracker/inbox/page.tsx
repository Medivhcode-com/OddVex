import type { Metadata } from "next";
import Link from "next/link";
import { InboxActions, InboxAnnouncer, UndoButton } from "@/components/app/inbox-actions";
import { PageHeader } from "@/components/app/page-header";
import { Badge, ButtonLink, EmptyState, Notice, Panel, PanelHeader } from "@/components/ui/primitives";
import type { Schemas } from "@oddvex/types";
import { api } from "@/lib/api";
import { requireFlag } from "@/lib/flags";
import { mayUse } from "@/lib/may-use";
import { formatDateTime, formatMoney } from "@/lib/format";
import { currentUser } from "@/lib/session";
import {
  formatDateRange,
  kindLabel,
  openLine,
  originLabel,
  resolutionLabel,
  shownNote,
  stateLabel,
  type Inbox,
  type InboxAccount,
  type InboxBet,
  type InboxException,
  type InboxResolutionPage,
} from "@/lib/sync-inbox";

export const metadata: Metadata = { title: "Sync inbox" };

const DESCRIPTION =
  "Which dates your sync accounts imported, and anything where the source and your OddVex record differ. You confirm every change, and only your OddVex record changes.";

/** One bet as one side recorded it. Every figure is the stored value the API sent. */
function BetFacts({ bet }: { bet: InboxBet }) {
  return (
    <li className="rounded-cell border border-line px-3 py-2 text-sm">
      <p className="font-medium">{bet.first_selection || "Bet"}</p>
      <p className="text-muted">
        {originLabel(bet.origin)} · {bet.sportsbook} · placed {formatDateTime(bet.placed_at)}
        {bet.leg_count > 1 ? ` · ${bet.leg_count} legs` : ""}
      </p>
      <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5 sm:grid-cols-4">
        <div>
          <dt className="text-xs text-muted">State</dt>
          <dd>{stateLabel(bet)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Stake</dt>
          <dd className="num">{formatMoney(bet.stake)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Payout</dt>
          <dd className="num">{bet.payout === null || bet.payout === undefined ? "None recorded" : formatMoney(bet.payout)}</dd>
        </div>
        {bet.origin !== "source" ? (
          <div>
            <dt className="text-xs text-muted">Profit</dt>
            <dd className="num">{bet.profit === null || bet.profit === undefined ? "None recorded" : formatMoney(bet.profit, { signed: true })}</dd>
          </div>
        ) : null}
      </dl>
    </li>
  );
}

function Side({ heading, side }: { heading: string; side: InboxException["source"] }) {
  return (
    <div className="min-w-0 space-y-2">
      <h4 className="text-sm font-semibold">{heading}</h4>
      <p className="text-sm">{side.summary}</p>
      {side.as_of ? <p className="text-xs text-muted">As the source sent it on {formatDateTime(side.as_of)}.</p> : null}
      {side.bets.length ? <ul className="space-y-2">{side.bets.map((bet, index) => <BetFacts key={`${bet.bet_id ?? "source"}-${index}`} bet={bet} />)}</ul> : null}
    </div>
  );
}

function ExceptionCard({ exception }: { exception: InboxException }) {
  const headingId = `inbox-${exception.id}`;
  return (
    <li>
      <article aria-labelledby={headingId} className="rounded-cell border border-line" data-testid={`inbox-${exception.kind}`}>
        <div className="flex flex-wrap items-center gap-2 px-4 py-3 sm:px-5">
          <Badge>{kindLabel(exception.kind)}</Badge>
          <h3 id={headingId} className="font-semibold">
            {exception.title}
            {exception.dates ? `: ${formatDateRange(exception.dates)}` : ""}
          </h3>
          <span className="text-sm text-muted">{exception.connection_label}</span>
        </div>
        <div className="grid gap-4 border-t border-line px-4 py-3 sm:px-5 md:grid-cols-2">
          <Side heading="Source recorded" side={exception.source} />
          <Side heading="Your OddVex record" side={exception.oddvex} />
        </div>
        <InboxActions
          exceptionId={exception.id}
          actions={exception.actions}
          correctionText={exception.correction_text ?? null}
          dismissText={exception.dismiss_text}
          title={exception.title}
        />
      </article>
    </li>
  );
}

function AccountRow({ account }: { account: InboxAccount }) {
  return (
    <li className="space-y-1 px-4 py-3 sm:px-5">
      <p className="font-medium">
        {account.label} {account.is_mock ? <Badge className="ml-1">Mock</Badge> : null}
      </p>
      <p className="text-sm text-muted">
        {account.comparison_note} {account.imports_succeeded} {account.imports_succeeded === 1 ? "import" : "imports"} finished
        {account.imports_failed ? `, ${account.imports_failed} failed` : ""}.
        {account.last_synced_at ? ` Last synced ${formatDateTime(account.last_synced_at)}.` : ""}
      </p>
      <p className="text-sm">{account.coverage_note}</p>
      {account.coverage.length ? (
        <ul className="flex flex-wrap gap-2 text-sm" aria-label={`Dates imported from ${account.label}`}>
          {account.coverage.map((range) => (
            <li key={range.from_date} className="rounded-cell border border-line px-2 py-0.5">
              {formatDateRange(range)}
            </li>
          ))}
          {account.coverage_total > account.coverage.length ? <li className="text-muted">and {account.coverage_total - account.coverage.length} earlier ranges</li> : null}
        </ul>
      ) : null}
    </li>
  );
}

export default async function SyncInboxPage() {
  await requireFlag("sync_inbox");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Sync inbox" description={DESCRIPTION} />
        <Panel>
          <EmptyState
            title="Log in to see your sync inbox"
            action={
              <div className="flex gap-3">
                <ButtonLink href="/signup?next=/app/tracker/inbox">Create an account</ButtonLink>
                <ButtonLink href="/login?next=/app/tracker/inbox" variant="secondary">Log in</ButtonLink>
              </div>
            }
          />
        </Panel>
      </>
    );
  }

  // The entry points ask the same question; asking it here too keeps every way in consistent. The API
  // enforces the entitlement either way.
  const entitlements = await api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null);
  if (!mayUse(entitlements, "sync_inbox")) {
    return (
      <>
        <PageHeader title="Sync inbox" description={DESCRIPTION} />
        <Notice tone="second" title="The sync inbox is not available on your account">
          <Link href="/app/tracker">Back to tracker</Link>.
        </Notice>
      </>
    );
  }

  let inbox: Inbox;
  let history: InboxResolutionPage;
  try {
    [inbox, history] = await Promise.all([
      api<Inbox>("/v1/sync/inbox", { auth: true, query: { limit: 200 } }),
      api<InboxResolutionPage>("/v1/sync/inbox/resolutions", { auth: true, query: { limit: 50 } }),
    ]);
  } catch {
    return (
      <>
        <PageHeader title="Sync inbox" description={DESCRIPTION} />
        <Notice tone="error" title="The inbox could not be loaded">
          Nothing was changed. <Link href="/app/tracker/inbox">Try again</Link>.
        </Notice>
      </>
    );
  }
  return (
    <InboxAnnouncer>
      <PageHeader
        title="Sync inbox"
        description={DESCRIPTION}
        actions={
          <ButtonLink href="/app/tracker" variant="secondary">
            Back to tracker
          </ButtonLink>
        }
      />
      <div className="space-y-5">
        <Panel aria-labelledby="accounts-heading">
          <PanelHeader id="accounts-heading" title="Accounts and dates imported" description="The dates each import brought in completely." />
          {inbox.accounts.length === 0 ? (
            <p className="px-4 py-4 text-sm text-muted sm:px-5">No sync account is connected. Connect one under Sportsbook sync on the tracker.</p>
          ) : (
            <ul className="divide-y divide-line">{inbox.accounts.map((account) => <AccountRow key={account.connection_id} account={account} />)}</ul>
          )}
        </Panel>

        <Panel aria-labelledby="needs-heading">
          <PanelHeader
            id="needs-heading"
            title="Needs a look"
            description={openLine(inbox)}
          />
          {inbox.exceptions.length === 0 ? (
            <EmptyState title="Nothing found">{inbox.summary}</EmptyState>
          ) : (
            <ul className="space-y-3 p-4 sm:p-5">{inbox.exceptions.map((exception) => <ExceptionCard key={exception.id} exception={exception} />)}</ul>
          )}
          {shownNote(inbox) ? <p className="border-t border-line px-4 py-2 text-sm text-muted sm:px-5">{shownNote(inbox)}</p> : null}
        </Panel>

        <Panel aria-labelledby="history-heading">
          <PanelHeader id="history-heading" title="History" description="Corrections and dismissals you confirmed. Each one can be undone while your bet is unchanged since." />
          {history.items.length === 0 ? (
            <p className="px-4 py-4 text-sm text-muted sm:px-5">Nothing yet.</p>
          ) : (
            <ul className="divide-y divide-line">
              {history.items.map((item) => (
                <li key={item.id} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 sm:px-5" data-testid="inbox-history-item">
                  <div className="min-w-0 text-sm">
                    <p className="font-medium">
                      {resolutionLabel(item)}: {item.shown.title}
                    </p>
                    <p className="text-muted">
                      {formatDateTime(item.created_at)}
                      {item.reverted_at ? ` · Undone ${formatDateTime(item.reverted_at)}` : ""}
                    </p>
                  </div>
                  {item.can_revert ? <UndoButton resolutionId={item.id} label={`${resolutionLabel(item)}: ${item.shown.title}`} /> : <Badge>Undone</Badge>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </InboxAnnouncer>
  );
}

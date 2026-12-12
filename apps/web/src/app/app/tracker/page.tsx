import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AutoSettleButton } from "@/components/app/auto-settle";
import { BetActions } from "@/components/app/bet-actions";
import { BetTagPicker, TagFilter } from "@/components/app/bet-tags";
import { BetForm } from "@/components/app/bet-form";
import { StakeReminderNotice } from "@/components/app/notification-settings";
import { SyncPanel } from "@/components/app/sync-panel";
import type { Schemas } from "@oddvex/types";
import { DollarAmounts, DollarCaption } from "@/components/app/dollar-amounts";
import { Explainable, ExplainablePrice, ExplainExempt, ExplainRoot, ExplainScope } from "@/components/app/explain";
import { PageHeader } from "@/components/app/page-header";
import { ProfitChart } from "@/components/ui/charts";
import { ResponsibleGamblingLine } from "@/components/ui/helpline";
import { Badge, ButtonLink, EmptyState, Panel, PanelHeader, Stat } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { betsQuery, readTagParam, tagNames } from "@/lib/bet-tags";
import { flagOn, getFlags } from "@/lib/flags";
import { formatDay, formatMoney, formatPercent, formatSignedPercent, titleCase } from "@/lib/format";
import { getLeagues, leagueLabel } from "@/lib/leagues";
import { mayUse } from "@/lib/may-use";
import { currentUser } from "@/lib/session";
import { loadEvery, settledDescription, settledPaging, trackerHref } from "@/lib/tracker";
import type { Bet, BetSummary, BetTag, BetTagList, Book, Breakdown, League } from "@/lib/types";

export const metadata: Metadata = { title: "Bet tracker" };

const RESULT_TONE: Record<string, "accent" | "error" | "neutral" | "warn"> = {
  won: "accent", half_won: "accent", lost: "error", half_lost: "error", push: "neutral", void: "neutral", cashout: "warn",
};

/** A tracker figure: rebuilt by the server from the account when explained (`POST /v1/bets/explain`). */
function Figure({ path, shown, label, text, idSuffix }: { path: string; shown: unknown; label: string; text: string; idSuffix?: string }) {
  return (
    <Explainable path={path} shown={shown} label={label} text={text} idSuffix={idSuffix}>
      {text}
    </Explainable>
  );
}

function BreakdownTable({ title, rows, label, field }: { title: string; rows: Breakdown[]; label: (key: string) => string; field: string }) {
  return (
    <Panel>
      <PanelHeader title={title} />
      {rows.length === 0 ? (
        <p className="px-5 py-6 text-sm text-muted">No settled bets yet.</p>
      ) : (
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Group</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Bets</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Profit</th>
              <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">ROI</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.key} className="border-t border-line">
                <th scope="row" className="px-4 py-2.5 text-left font-medium sm:px-5">{label(row.key)}</th>
                <td className="num px-2 py-2.5 text-right text-muted">
                  <Figure path={`${field}[${index}].bets`} shown={row.bets} label={`${label(row.key)} bets`} text={String(row.bets)} />
                </td>
                <td className={`num px-2 py-2.5 text-right ${row.profit > 0 ? "text-accent" : row.profit < 0 ? "text-error" : ""}`}>
                  <Figure path={`${field}[${index}].profit`} shown={row.profit} label={`${label(row.key)} profit`} text={formatMoney(row.profit, { signed: true })} />
                </td>
                <td className="num px-4 py-2.5 text-right text-muted sm:px-5">
                  <Figure path={`${field}[${index}].roi`} shown={row.roi} label={`${label(row.key)} ROI`} text={formatPercent(row.roi)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}

/** Bet tags (F15), while the flag is on: the account's tags, for the names and the picker. */
type TagsView = { tags: BetTag[] } | null;

function BetRow({ bet, leagues, tags }: { bet: Bet; leagues: League[]; tags: TagsView }) {
  const title = bet.legs.length === 1 ? bet.legs[0].selection : `${bet.legs.length}-leg ${bet.bet_type === "sgp" ? "same-game parlay" : "parlay"}`;
  const league = bet.legs[0]?.league;
  return (
    <li className="border-t border-line px-4 py-3.5 first:border-t-0 sm:px-5">
      <ExplainScope carrier={`bet:${bet.id}`} source={{ kind: "bet", betId: bet.id }}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p className="font-medium">{title}</p>
          {bet.legs.length > 1 ? (
            <ul className="mt-1 space-y-0.5 text-sm text-muted">
              {bet.legs.map((leg, index) => (
                <li key={leg.id}>
                  {leg.selection} <ExplainablePrice path={`legs[${index}].price`} price={leg.price} label={`${leg.selection} price`} />
                  <DollarAmounts dollars={leg.dollars} />
                </li>
              ))}
            </ul>
          ) : null}
          <p className="mt-1 text-sm text-muted">
            {[bet.legs.length === 1 ? bet.legs[0].event_label : null, league ? leagueLabel(leagues, league) : null, bet.sportsbook].filter(Boolean).join(", ")}
            {", "}
            <time dateTime={bet.placed_at}>{formatDay(bet.placed_at)}</time>
            {bet.source === "sync" ? <Badge className="ml-2">Synced</Badge> : null}
          </p>
          {bet.notes ? <p className="mt-1 text-sm text-muted">Note: {bet.notes}</p> : null}
          {tags && bet.tag_ids?.length ? <p className="mt-1 text-sm text-muted">Tags: {tagNames(bet.tag_ids, tags.tags).join(", ")}</p> : null}
        </div>
        <dl className="flex shrink-0 items-start gap-5 text-right text-sm">
          <div>
            <dt className="text-xs text-muted">Odds</dt>
            <dd>
              <ExplainablePrice path="combined_price" price={bet.combined_price} label="Odds" className="font-medium" />
              <DollarAmounts dollars={bet.combined_price_dollars} className="max-w-48" />
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted">Stake</dt>
            <dd className="num"><Figure path="stake" shown={bet.stake} label="Stake" text={formatMoney(bet.stake)} /></dd>
          </div>
          {bet.clv !== null && bet.clv !== undefined ? (
            <div>
              <dt className="text-xs text-muted">CLV</dt>
              <dd className="num"><Figure path="clv" shown={bet.clv} label="Closing line value" text={formatSignedPercent(bet.clv)} /></dd>
            </div>
          ) : null}
          {bet.status === "pending" ? (
            <div>
              <dt className="text-xs text-muted">To return</dt>
              <dd className="num"><Figure path="potential_payout" shown={bet.potential_payout} label="To return" text={formatMoney(bet.potential_payout)} /></dd>
            </div>
          ) : (
            <div>
              <dt className="text-xs text-muted">Profit</dt>
              <dd className={`num font-medium ${(bet.profit ?? 0) > 0 ? "text-accent" : (bet.profit ?? 0) < 0 ? "text-error" : ""}`}>{bet.profit === null || bet.profit === undefined ? formatMoney(0, { signed: true }) : <Figure path="profit" shown={bet.profit} label="Profit" text={formatMoney(bet.profit, { signed: true })} />}</dd>
            </div>
          )}
        </dl>
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <span className="flex flex-wrap items-center gap-1.5">
          {bet.status === "settled" && bet.result ? <Badge tone={RESULT_TONE[bet.result] ?? "neutral"}>{titleCase(bet.result)}</Badge> : <Badge tone="second">Open</Badge>}
          {bet.settled_by === "auto" ? <Badge>Settled from final score</Badge> : null}
          {bet.status === "pending" && bet.legs.every((leg) => leg.gradeable) ? <Badge>Tied to a game</Badge> : null}
        </span>
        <span className="flex flex-wrap items-center gap-2">
          {tags ? <BetTagPicker key={`${bet.id}-${(bet.tag_ids ?? []).join(",")}`} betId={bet.id} label={title} tags={tags.tags} chosen={bet.tag_ids ?? []} /> : null}
          <BetActions key={`${bet.id}-${bet.status}-${bet.updated_at}`} bet={bet} label={title} />
        </span>
      </div>
      </ExplainScope>
    </li>
  );
}

export default async function TrackerPage({ searchParams }: { searchParams: Promise<{ page?: string | string[]; tag?: string | string[] }> }) {
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Bet tracker" description="Log bets in any odds format, settle them, and see profit, ROI and closing line value by sport, market and book." />
        <Panel>
          <EmptyState
            title="Log in to track your bets"
            action={
              <div className="flex gap-3">
                <ButtonLink href="/signup?next=/app/tracker">Create an account</ButtonLink>
                <ButtonLink href="/login?next=/app/tracker" variant="secondary">Log in</ButtonLink>
              </div>
            }
          >
            Your bets are private to your account. You can delete them, and your account, at any time.
          </EmptyState>
        </Panel>
      </>
    );
  }

  const reminder = await api<Schemas["StakeReminderOut"]>("/v1/me/stake-reminder", { auth: true }).catch(() => null);
  const flags = await getFlags();
  const analytics = flagOn(flags, "tracker_analytics");
  const tagsOn = flagOn(flags, "bet_tags");
  const inboxOn = flagOn(flags, "sync_inbox");
  const leakOn = flagOn(flags, "leak_report") && flagOn(flags, "snapshot_archive");
  const recordsOn = flagOn(flags, "records_pack");
  // The entitlements are read once, only while a flag that needs them is on.
  const entitlements =
    inboxOn || leakOn || recordsOn || tagsOn
      ? await api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null)
      : null;
  // Bet tags (F15): while the flag is off nothing is read for it and every request below is
  // the request of the release before (`betsQuery`). On, the tags show only when the server
  // says this account may use them and the list could be read; otherwise the tracker is the
  // one without tags. A `tag` that is not one of the account's (deleted since) is dropped.
  const params = await searchParams;
  const tagList =
    tagsOn && mayUse(entitlements, "bet_tags") ? await api<BetTagList>("/v1/bet-tags", { auth: true }).catch(() => null) : null;
  const tagsView: TagsView = tagList ? { tags: tagList.tags } : null;
  const wanted = tagsView ? readTagParam(params.tag) : null;
  const tag = wanted !== null && tagsView?.tags.some((one) => one.id === wanted) ? wanted : null;
  // Sync inbox (F02): the entry point shows only when its flag is on and the server says
  // this account may use it. While the flag is off nothing is read for it.
  const inbox = inboxOn && mayUse(entitlements, "sync_inbox");
  // Leak Report (F03): the link shows only when both flags are on and the server says this
  // account may use it. While either flag is off nothing is read for it.
  const leak = leakOn && mayUse(entitlements, "leak_report");
  // F05: the records pack's entry point, shown only with its flag on and the server's "yes".
  const records = recordsOn && mayUse(entitlements, "records_pack");
  // Open bets have their own request, read to the end, so none is pushed out of the list by
  // newer settled bets. Settled bets are read one page at a time; the page is in the address.
  const [summary, open, leagues, books, syncProviders, syncConnections] = await Promise.all([
    api<BetSummary>("/v1/bets/summary", { auth: true }),
    loadEvery((offset, limit) => api<Bet[]>("/v1/bets", { auth: true, query: betsQuery({ status: "pending", limit, offset }, tagsView !== null, tag) })),
    getLeagues(),
    api<Book[]>("/v1/sportsbooks"),
    api<Schemas["SyncProviderOut"][]>("/v1/sync/providers", { auth: true }).catch(() => []),
    api<Schemas["SyncConnectionOut"][]>("/v1/sync/connections", { auth: true }).catch(() => []),
  ]);
  const { totals } = summary;
  // With a tag picked, the latest page of that tag's settled bets is shown, without paging.
  const paging = tag ? settledPaging(undefined, 0) : settledPaging(params.page, totals.settled_count);
  // A page that no longer exists (the last bet on it was deleted) goes to the last page that does.
  if (!paging.canonical) redirect(trackerHref(paging.page));
  const settled = await api<Bet[]>("/v1/bets", { auth: true, query: betsQuery({ status: "settled", limit: paging.limit, offset: paging.offset }, tagsView !== null, tag) });
  // The count was read a moment before the page. If a bet left the last page in between, step back a page.
  if (settled.length === 0 && paging.page > 1) redirect(trackerHref(paging.page - 1));
  const timeline = summary.timeline.map((point) => ({ t: new Date(point.date).getTime(), v: point.cumulative_profit }));

  const explainOn = flagOn(await getFlags(), "tap_to_explain");
  const money = (path: string, value: number, label: string, signed = false) => (
    <Figure path={path} shown={value} label={label} text={formatMoney(value, { signed })} />
  );

  return (
    <ExplainRoot enabled={explainOn} open={null} base="/app/tracker">
      <ExplainScope carrier="summary" source={{ kind: "summary" }}>
      <PageHeader
        title="Bet tracker"
        description="Results you enter yourself are self-reported. Past results don't predict future ones."
        actions={
          inbox || leak || records || tagsView ? (
            <div className="flex flex-wrap gap-2">
              {inbox ? (
                <ButtonLink href="/app/tracker/inbox" variant="secondary">
                  Sync inbox
                </ButtonLink>
              ) : null}
              {analytics ? (
                <ButtonLink href="/app/tracker/analytics" variant="secondary">
                  Analytics
                </ButtonLink>
              ) : null}
              {leak ? (
                <ButtonLink href="/app/tracker/leak" variant="secondary">
                  Leak Report
                </ButtonLink>
              ) : null}
              {records ? (
                <ButtonLink href="/app/tracker/records" variant="secondary">
                  Records and tax
                </ButtonLink>
              ) : null}
              {tagsView ? (
                <ButtonLink href="/app/tracker/tags" variant="secondary">
                  Manage tags
                </ButtonLink>
              ) : null}
            </div>
          ) : analytics ? (
            <ButtonLink href="/app/tracker/analytics" variant="secondary">
              Analytics
            </ButtonLink>
          ) : undefined
        }
      />
      <div className="space-y-5">
        {reminder ? (
          <ExplainExempt reason="outside" item="F23">
            <StakeReminderNotice reminder={reminder} />
          </ExplainExempt>
        ) : null}
        <DollarCaption answer={[open, settled]} />
        <Panel aria-labelledby="perf-heading">
          <PanelHeader
            id="perf-heading"
            title="Performance"
            description={
              <>
                <Figure path="totals.settled_count" shown={totals.settled_count} label="Settled bets" text={String(totals.settled_count)} /> settled{" "}
                {totals.settled_count === 1 ? "bet" : "bets"}
              </>
            }
          />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-5">
            <Stat label="Profit" value={money("totals.profit", totals.profit, "Profit", true)} tone={totals.profit > 0 ? "accent" : totals.profit < 0 ? "error" : undefined} />
            <Stat
              label="ROI"
              value={<Figure path="totals.roi" shown={totals.roi} label="ROI" text={formatPercent(totals.roi)} />}
              hint={<>{money("totals.staked", totals.staked, "Staked")} staked</>}
            />
            <Stat
              label="Record"
              value={
                <>
                  <Figure path="totals.wins" shown={totals.wins} label="Won" text={String(totals.wins)} />-
                  <Figure path="totals.losses" shown={totals.losses} label="Lost" text={String(totals.losses)} />-
                  <Figure path="totals.pushes" shown={totals.pushes} label="Push" text={String(totals.pushes)} />
                </>
              }
              hint="Won, lost, push"
            />
            <Stat
              label="Closing line value"
              value={<Figure path="totals.avg_clv" shown={totals.avg_clv} label="Closing line value" text={formatSignedPercent(totals.avg_clv)} />}
              hint="Average, where a closing price was recorded"
            />
            <Stat
              label="Open bets"
              value={<Figure path="totals.pending_count" shown={totals.pending_count} label="Open bets" text={String(totals.pending_count)} />}
              hint={<>{money("totals.pending_exposure", totals.pending_exposure, "At risk")} at risk</>}
            />
          </dl>
          <div className="border-t border-line p-3 sm:p-5">
            <ProfitChart points={timeline} summary={`Cumulative profit over time, currently ${formatMoney(totals.profit, { signed: true })}`} />
            {explainOn && summary.timeline.length ? (
              <p className="mt-2 text-xs">
                <Explainable
                  path="timeline[*].cumulative_profit"
                  shown={summary.timeline.map((point) => point.cumulative_profit)}
                  label="Cumulative profit over time"
                  text=""
                >
                  Explain this line
                </Explainable>
              </p>
            ) : null}
          </div>
        </Panel>

        <Panel aria-labelledby="log-heading">
          <PanelHeader id="log-heading" title="Log a bet" description="OddVex records the bet. It does not place it." />
          <BetForm leagues={leagues} sportsbooks={books.map((book) => book.name)} />
          {/* Help stays one step away on the screens where stakes are entered: here and under Sportsbook sync. */}
          <ResponsibleGamblingLine more className="border-t border-line px-4 py-3 sm:px-5" data-testid="tracker-help" />
        </Panel>

        {tagsView ? (
          <div className="flex flex-wrap items-end gap-3">
            <TagFilter tags={tagsView.tags} current={tag} />
            {tag ? <p className="pb-3 text-sm text-muted">Showing open bets and the latest settled bets with this tag. Totals above cover every bet.</p> : null}
          </div>
        ) : null}

        <Panel aria-labelledby="open-heading">
          <PanelHeader
            id="open-heading"
            title="Open bets"
            description={
              <>
                <Figure path="totals.pending_count" shown={totals.pending_count} label="Open bets" text={String(totals.pending_count)} idSuffix=":heading" /> open
              </>
            } action={open.length ? <AutoSettleButton /> : undefined} />
          {open.length === 0 ? <EmptyState title="No open bets">Bets you log appear here until you settle them.</EmptyState> : <ul>{open.map((bet) => <BetRow key={bet.id} bet={bet} leagues={leagues} tags={tagsView} />)}</ul>}
        </Panel>

        <div className="grid gap-5 lg:grid-cols-2">
          <BreakdownTable title="By sport" field="by_sport" rows={summary.by_sport} label={(key) => leagueLabel(leagues, key)} />
          <BreakdownTable title="By market" field="by_market" rows={summary.by_market} label={titleCase} />
          <BreakdownTable title="By sportsbook" field="by_sportsbook" rows={summary.by_sportsbook} label={(key) => key} />
          <BreakdownTable title="By bet type" field="by_bet_type" rows={summary.by_bet_type} label={(key) => (key === "sgp" ? "Same-game parlay" : titleCase(key))} />
        </div>

        <Panel aria-labelledby="sync-heading">
          <PanelHeader id="sync-heading" title="Sportsbook sync" description="Import bets from a connected account without typing them in." />
          <SyncPanel providers={syncProviders} connections={syncConnections} />
          <ResponsibleGamblingLine more className="border-t border-line px-4 py-3 sm:px-5" data-testid="sync-help" />
        </Panel>

        <Panel id="settled" aria-labelledby="settled-heading" className="scroll-mt-20">
          <PanelHeader
            id="settled-heading"
            title="Settled bets"
            description={tag ? undefined : <ExplainExempt reason="count">{settledDescription(paging, settled.length, totals.settled_count)}</ExplainExempt>}
          />
          {settled.length === 0 ? (
            <EmptyState title="Nothing settled yet">Settle an open bet to start building your record.</EmptyState>
          ) : (
            <ul>
              {settled.map((bet) => (
                <BetRow key={bet.id} bet={bet} leagues={leagues} tags={tagsView} />
              ))}
            </ul>
          )}
          {paging.pages > 1 ? (
            <nav aria-label="Pages of settled bets" className="flex items-center justify-between gap-3 border-t border-line px-4 py-2 sm:px-5">
              {paging.page > 1 ? (
                <Link href={trackerHref(paging.page - 1, "settled")} className="inline-flex min-h-11 items-center text-sm underline underline-offset-4">
                  Newer bets
                </Link>
              ) : (
                <span />
              )}
              <ExplainExempt reason="count">
                <span className="text-sm text-muted">
                  Page {paging.page} of {paging.pages}
                </span>
              </ExplainExempt>
              {paging.page < paging.pages ? (
                <Link href={trackerHref(paging.page + 1, "settled")} className="inline-flex min-h-11 items-center text-sm underline underline-offset-4">
                  Older bets
                </Link>
              ) : (
                <span />
              )}
            </nav>
          ) : null}
        </Panel>
      </div>
      </ExplainScope>
    </ExplainRoot>
  );
}

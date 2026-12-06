import type { Metadata } from "next";
import Link from "next/link";
import type { Schemas } from "@oddvex/types";
import { Price } from "@/components/app/odds-format";
import { PageHeader } from "@/components/app/page-header";
import { ButtonLink, EmptyState, Notice, Panel, PanelHeader, Stat } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { flagOn, requireFlag } from "@/lib/flags";
import { formatDateTime, formatMoney, formatPercent, formatSignedPercent } from "@/lib/format";
import { breakdownUnavailableText, intervalText, leakPath, overpaidText, reasonLabel, type LeakBet, type LeakBreakdown, type LeakReason, type LeakWeek } from "@/lib/leak";
import { mayUse } from "@/lib/may-use";
import { currentUser } from "@/lib/session";

export const metadata: Metadata = { title: "Leak Report" };

const DESCRIPTION =
  "What your bets cost beyond the vig in one week: what you paid above the best price at your books, your results, and your prices against the best close. Computed from your own bets and the price archive.";

/** The plan the API names in a refusal, if any. */
function requiredPlan(details: unknown): string | null {
  if (details && typeof details === "object" && "required_plan" in details) {
    const plan = (details as { required_plan?: unknown }).required_plan;
    return typeof plan === "string" ? plan : null;
  }
  return null;
}

function ScrollTable({ children }: { children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
      <table className="w-full min-w-[44rem] border-collapse text-sm">{children}</table>
    </div>
  );
}

function Reasons({ reasons, maxGap }: { reasons: LeakReason[] | null | undefined; maxGap: number | null | undefined }) {
  if (!reasons || reasons.length === 0) return null;
  return (
    <ul className="space-y-1 border-t border-line px-4 py-3 text-sm text-muted sm:px-5">
      {reasons.map((item) => (
        <li key={item.reason}>
          {item.count} {item.count === 1 ? "bet" : "bets"}: {reasonLabel(item.reason, maxGap)}
        </li>
      ))}
    </ul>
  );
}

function WeekLinks({ week }: { week: LeakWeek | LeakBreakdown }) {
  return (
    <nav aria-label="Weeks" className="flex flex-wrap gap-3 text-sm">
      {week.previous_week ? <Link href={`/app/tracker/leak?week=${week.previous_week}`}>Previous week ({week.previous_week})</Link> : null}
      {week.next_week ? <Link href={`/app/tracker/leak?week=${week.next_week}`}>Next week ({week.next_week})</Link> : null}
    </nav>
  );
}

function Headline({ report }: { report: LeakWeek }) {
  const { cost, results, clv } = report;
  const maxGap = report.max_gap_seconds;
  const minSample = report.min_interval_sample;
  return (
    <>
      <Panel aria-labelledby="leak-cost">
        <PanelHeader id="leak-cost" title="Paid above the best price at your books" description="Per bet, the stake times one less your price over the best price at your books when you placed it." />
        {cost && cost.status === "ok" ? (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
            <Stat label="Paid above the best price" value={overpaidText(cost.overpaid, cost.priced)} hint={`On ${cost.priced ?? 0} of ${report.bets_count} bets OddVex could price`} />
            <Stat label="Share of the amount staked" value={formatPercent(cost.share)} hint={intervalText(cost.share_low, cost.share_high, cost.interval_reason, minSample)} />
            <Stat label="At or above the best price" value={`${cost.at_or_better ?? 0} of ${cost.priced ?? 0}`} />
          </dl>
        ) : (
          <p className="px-5 py-6 text-sm text-muted">This week has more than {report.max_bets} bets, so it is not priced.</p>
        )}
        {report.placement_pruning_possible ? (
          <p className="border-t border-line px-4 py-3 text-sm text-muted sm:px-5">Older placement captures of popular games are not all kept, so some bets of this week can no longer be priced.</p>
        ) : null}
        <Reasons reasons={cost?.reasons} maxGap={maxGap} />
      </Panel>
      <Panel aria-labelledby="leak-clv">
        <PanelHeader id="leak-clv" title="Your prices against the best close at your books" description="Your price over the best price at your books at the last capture before the start, less one. It can differ from the tracker's closing line value, which uses the closing price recorded on the bet." />
        {clv && clv.status === "ok" ? (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
            <Stat label="Average" value={formatSignedPercent(clv.average)} hint={intervalText(clv.low, clv.high, clv.interval_reason, minSample, true)} />
            <Stat label="Better than the close" value={`${clv.beat_close ?? 0} of ${clv.sample ?? 0}`} />
            <Stat label="Games not closed yet" value={clv.pending_close ?? 0} />
          </dl>
        ) : (
          <p className="px-5 py-6 text-sm text-muted">This week has more than {report.max_bets} bets, so it is not priced.</p>
        )}
        <Reasons reasons={clv?.reasons} maxGap={maxGap} />
      </Panel>
      {results ? (
        <Panel aria-labelledby="leak-results">
          <PanelHeader id="leak-results" title="Net result" description={`${results.sample} settled bets with a recorded result; ${results.pending} open.`} />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
            <Stat label="Profit" value={formatMoney(results.profit, { signed: true })} hint={`${formatMoney(results.staked)} staked`} />
            <Stat label="ROI" value={formatPercent(results.roi)} hint={intervalText(results.roi_low, results.roi_high, results.interval_reason, minSample, true)} />
          </dl>
        </Panel>
      ) : null}
    </>
  );
}

function BetRow({ bet, maxGap }: { bet: LeakBet; maxGap: number | null | undefined }) {
  return (
    <tr className="border-t border-line">
      <th scope="row" className="px-4 py-2.5 text-left font-medium sm:px-5">
        {bet.selection || bet.bet_type}
        <span className="block text-xs text-muted">{formatDateTime(bet.placed_at)}</span>
      </th>
      <td className="num px-2 py-2.5 text-right">{formatMoney(bet.stake)}</td>
      <td className="px-2 py-2.5 text-right"><Price price={bet.your_price} /></td>
      <td className="px-2 py-2.5 text-right">{bet.best ? <><Price price={bet.best.price} /> <span className="text-xs text-muted">{bet.best.sportsbook.name}</span></> : <span className="text-xs text-muted">{bet.cost_reason ? reasonLabel(bet.cost_reason, maxGap) : "n/a"}</span>}</td>
      <td className="num px-2 py-2.5 text-right">{bet.overpaid === null || bet.overpaid === undefined ? "n/a" : formatMoney(bet.overpaid)}</td>
      <td className="px-4 py-2.5 text-right sm:px-5">{bet.clv === null || bet.clv === undefined ? <span className="text-xs text-muted">{bet.clv_reason ? reasonLabel(bet.clv_reason, maxGap) : "n/a"}</span> : formatSignedPercent(bet.clv)}</td>
    </tr>
  );
}

function Breakdown({ breakdown }: { breakdown: LeakBreakdown }) {
  const maxGap = breakdown.max_gap_seconds;
  const minSample = breakdown.min_interval_sample;
  return (
    <>
      <Panel aria-labelledby="leak-types">
        <PanelHeader id="leak-types" title="Results by bet type" description="The ROI is over settled bets with a recorded profit, void bets left out; open bets count under Bets only." />
        <ScrollTable>
          <caption className="sr-only">Results by bet type: bets, bets in the ROI, staked, profit, and ROI with its interval</caption>
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Bet type</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Bets</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">In the ROI</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Staked</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Profit</th>
              <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">ROI</th>
            </tr>
          </thead>
          <tbody>
            {(breakdown.by_bet_type ?? []).map((row) => (
              <tr key={row.key} className="border-t border-line">
                <th scope="row" className="px-4 py-2.5 text-left font-medium sm:px-5">{row.key}</th>
                <td className="num px-2 py-2.5 text-right">{row.bets}</td>
                <td className="num px-2 py-2.5 text-right">{row.sample}</td>
                <td className="num px-2 py-2.5 text-right">{formatMoney(row.staked)}</td>
                <td className="num px-2 py-2.5 text-right">{formatMoney(row.profit, { signed: true })}</td>
                <td className="num px-4 py-2.5 text-right sm:px-5">
                  {formatPercent(row.roi)}
                  <span className="block text-xs text-muted">{intervalText(row.roi_low, row.roi_high, row.interval_reason, minSample, true)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </ScrollTable>
      </Panel>
      <Panel aria-labelledby="leak-bets">
        <PanelHeader id="leak-bets" title="Each bet" />
        {breakdown.bets_status === "too_many_bets" ? (
          <p className="px-5 py-6 text-sm text-muted">This week has more than {breakdown.max_bets} bets, so bets are not listed.</p>
        ) : (
          <ScrollTable>
            <caption className="sr-only">Each bet: stake, your price, the best price at your books, the amount paid above it and the price against the close</caption>
            <thead>
              <tr className="text-xs text-muted">
                <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Bet</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">Stake</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">Your price</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">Best at your books</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">Paid above</th>
                <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">Against the close</th>
              </tr>
            </thead>
            <tbody>
              {(breakdown.bets ?? []).map((bet) => (
                <BetRow key={bet.bet_id} bet={bet} maxGap={maxGap} />
              ))}
            </tbody>
          </ScrollTable>
        )}
      </Panel>
    </>
  );
}

export default async function LeakReportPage({ searchParams }: { searchParams: Promise<{ week?: string }> }) {
  const flags = await requireFlag("leak_report", "snapshot_archive");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Leak Report" description={DESCRIPTION} />
        <Panel>
          <EmptyState title="Log in to see your Leak Report" action={<ButtonLink href="/login?next=/app/tracker/leak">Log in</ButtonLink>}>
            The report is computed from the bets you track, and is private to your account.
          </EmptyState>
        </Panel>
      </>
    );
  }
  const back = (
    <ButtonLink href="/app/tracker" variant="secondary">
      Back to the tracker
    </ButtonLink>
  );
  const week = (await searchParams).week;
  const entitlements = await api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null);
  let report: LeakWeek;
  try {
    report = await api<LeakWeek>(leakPath("headline", week), { auth: true });
  } catch (error) {
    if (error instanceof ApiError && error.status === 403) {
      return (
        <>
          <PageHeader title="Leak Report" description={DESCRIPTION} actions={back} />
          <Notice title="Not included in your plan">
            Your plan does not include this week or view of the Leak Report{requiredPlan(error.details) ? `; the ${requiredPlan(error.details)} plan does` : ""}.
          </Notice>
        </>
      );
    }
    throw error;
  }
  if (report.suppressed) {
    return (
      <>
        <PageHeader title="Leak Report" description={DESCRIPTION} actions={back} />
        <Notice title="Paused">{report.note}</Notice>
      </>
    );
  }
  let breakdown: LeakBreakdown | null = null;
  let breakdownProblem: string | null = null;
  if (mayUse(entitlements, "leak_report.breakdown")) {
    try {
      breakdown = await api<LeakBreakdown>(leakPath("breakdown", report.week), { auth: true });
    } catch (error) {
      // The headline is shown; the reader is told why the breakdown is not.
      breakdownProblem = breakdownUnavailableText(error instanceof ApiError ? error.status : null);
    }
  }
  const inbox = flagOn(flags, "sync_inbox") && mayUse(entitlements, "sync_inbox");
  return (
    <>
      <PageHeader title={`Leak Report, ${report.week}`} description={DESCRIPTION} actions={back} />
      <div className="space-y-5">
        <p className="text-sm text-muted">
          As of {formatDateTime(report.as_of)}. {report.data_mode === "synthetic" ? "Synthetic data." : null} {report.complete ? "The week has ended." : "The week is still running."}
        </p>
        <WeekLinks week={report} />
        {inbox ? (
          <p className="text-sm">
            Likely duplicates or grading disagreements in your <Link href="/app/tracker/inbox">Sync inbox</Link> count here until you resolve them.
          </p>
        ) : null}
        <Headline report={report} />
        {breakdown && !breakdown.suppressed ? <Breakdown breakdown={breakdown} /> : null}
        {breakdownProblem ? <Notice title="Breakdown not shown">{breakdownProblem}</Notice> : null}
      </div>
    </>
  );
}

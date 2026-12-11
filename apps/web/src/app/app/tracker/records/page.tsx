import type { Metadata } from "next";
import type { Schemas } from "@oddvex/types";
import { PageHeader } from "@/components/app/page-header";
import { DeviceTimeZone, RecordsExport, RecordsImport } from "@/components/app/records";
import { ButtonLink, EmptyState, Notice, Panel, PanelHeader, Stat } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { requireFlag } from "@/lib/flags";
import { mayUse } from "@/lib/may-use";
import { bookStatusText, dayStatusText, DEFAULT_TIME_ZONE, dollars, isTimeZone, limitedByText, lossCapLabel, REPORT_TIMEOUT_MS, reportFailureText, TIME_ZONE_LABELS, type RecordsOverview, type TaxYearReport } from "@/lib/records";
import { currentUser } from "@/lib/session";

export const metadata: Metadata = { title: "Records and tax" };

const DESCRIPTION = "Winnings and losses of your settled bets by tax year, sportsbook and day, compared with statements you import. Records, not a tax return or tax advice.";

function ScrollTable({ caption, children }: { caption: string; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${caption}. Table, scrolls sideways`}>
      <table className="w-full min-w-[40rem] border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

const th = "px-3 py-2 text-right font-medium";
const td = "num px-3 py-2 text-right";

function YearAndZone({ overview, year, tz }: { overview: RecordsOverview; year: number; tz: string }) {
  return (
    <form method="get" className="flex flex-wrap items-end gap-3">
      <div>
        <label htmlFor="records-year" className="mb-1.5 block text-sm font-medium">Tax year</label>
        <select id="records-year" name="year" defaultValue={String(year)} className="min-h-11 rounded-cell border border-line-strong bg-bg px-3">
          {overview.tax_years.map((option) => (
            <option key={option} value={option}>{option}</option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor="records-tz" className="mb-1.5 block text-sm font-medium">Time zone for days</label>
        <select id="records-tz" name="tz" defaultValue={tz} className="min-h-11 rounded-cell border border-line-strong bg-bg px-3">
          {overview.time_zones.map((zone) => (
            <option key={zone} value={zone}>{TIME_ZONE_LABELS[zone]}</option>
          ))}
        </select>
      </div>
      <button type="submit" className="min-h-11 rounded-cell border border-line-strong px-4 text-sm font-medium">Show</button>
    </form>
  );
}

function Totals({ report }: { report: TaxYearReport }) {
  const t = report.totals;
  return (
    <Panel aria-labelledby="records-totals">
      <PanelHeader id="records-totals" title={`Tax year ${report.tax_year}`} description={`${t.wagers} settled ${t.wagers === 1 ? "bet" : "bets"}, counted in ${TIME_ZONE_LABELS[report.time_zone]} days. Computed ${report.as_of.slice(0, 16).replace("T", " ")} UTC.`} />
      <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-4">
        <Stat label="Winnings" value={dollars(t.winnings)} hint="Profits of winning bets" />
        <Stat label="Losses" value={dollars(t.losses)} hint="Losing bets, as a positive amount" />
        <Stat label="Net" value={dollars(t.net)} />
        <Stat label="Bets dated by placement" value={t.dated_by_placement} hint={t.wagers_without_amount ? `${t.wagers_without_amount} settled without an amount, left out` : "No settlement time recorded"} />
      </dl>
      <p className="border-t border-line px-4 py-3 text-sm text-muted sm:px-5">{report.note}</p>
    </Panel>
  );
}

function BySportsbook({ report }: { report: TaxYearReport }) {
  return (
    <Panel aria-labelledby="records-books">
      <PanelHeader id="records-books" title="By sportsbook" description="Your tracker against the statements you imported, on the days they cover. A difference is the statement less the tracker." />
      {report.by_sportsbook.length === 0 ? (
        <p className="px-5 py-6 text-sm text-muted">No settled bets or statements in this year.</p>
      ) : (
        <ScrollTable caption="Winnings, losses and net by sportsbook, with the statement comparison">
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="px-3 py-2 text-left font-medium">Sportsbook</th>
              <th scope="col" className={th}>Bets</th>
              <th scope="col" className={th}>Winnings</th>
              <th scope="col" className={th}>Losses</th>
              <th scope="col" className={th}>Net</th>
              <th scope="col" className={th}>Covered days</th>
              <th scope="col" className={th}>Statement net</th>
              <th scope="col" className={th}>Difference</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">Comparison</th>
            </tr>
          </thead>
          <tbody>
            {report.by_sportsbook.map((book) => (
              <tr key={book.sportsbook} className="border-t border-line">
                <th scope="row" className="px-3 py-2 text-left font-medium">{book.sportsbook}</th>
                <td className={td}>{book.wagers}</td>
                <td className={td}>{dollars(book.winnings)}</td>
                <td className={td}>{dollars(book.losses)}</td>
                <td className={td}>{dollars(book.net)}</td>
                <td className={td}>{book.covered_days}</td>
                <td className={td}>{book.covered_days ? dollars(book.statement_net) : "—"}</td>
                <td className={td}>{book.covered_days ? dollars(book.difference_net) : "—"}</td>
                <td className="px-3 py-2 text-left">{bookStatusText(book.status)}</td>
              </tr>
            ))}
          </tbody>
        </ScrollTable>
      )}
    </Panel>
  );
}

function MissingPeriods({ report }: { report: TaxYearReport }) {
  return (
    <Panel aria-labelledby="records-missing">
      <PanelHeader id="records-missing" title="Missing periods" description={`Days no imported statement covers, through ${report.through}. Bets in them have nothing to compare with.`} />
      {report.missing_periods.length === 0 ? (
        <p className="px-5 py-6 text-sm text-muted">Every day of every sportsbook here is covered by a statement.</p>
      ) : (
        <ScrollTable caption="Missing periods by sportsbook">
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="px-3 py-2 text-left font-medium">Sportsbook</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">From</th>
              <th scope="col" className="px-3 py-2 text-left font-medium">To</th>
              <th scope="col" className={th}>Days</th>
              <th scope="col" className={th}>Bets in the period</th>
            </tr>
          </thead>
          <tbody>
            {report.missing_periods.map((gap) => (
              <tr key={`${gap.sportsbook}-${gap.start}`} className="border-t border-line">
                <th scope="row" className="px-3 py-2 text-left font-medium">{gap.sportsbook}</th>
                <td className="num px-3 py-2">{gap.start}</td>
                <td className="num px-3 py-2">{gap.end}</td>
                <td className={td}>{gap.days}</td>
                <td className={td}>{gap.wagers}</td>
              </tr>
            ))}
          </tbody>
        </ScrollTable>
      )}
    </Panel>
  );
}

function Estimate({ estimate }: { estimate: NonNullable<TaxYearReport["estimate"]> }) {
  return (
    <Panel aria-labelledby="records-estimate">
      <PanelHeader id="records-estimate" title={estimate.label} description={`From ${estimate.wagers} settled ${estimate.wagers === 1 ? "bet" : "bets"}; ${estimate.wagers_without_amount} without an amount left out. Computed ${estimate.as_of.slice(0, 16).replace("T", " ")} UTC.`} />
      {estimate.status === "estimated" ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-4">
          <Stat label="Deductible losses (estimate)" value={dollars(estimate.deductible_estimate)} hint={limitedByText(estimate.limited_by)} />
          <Stat label={lossCapLabel(estimate.loss_fraction)} value={dollars(estimate.loss_cap)} />
          <Stat label="Winnings" value={dollars(estimate.winnings)} />
          <Stat label="Losses" value={dollars(estimate.losses)} />
        </dl>
      ) : null}
      <div className="space-y-2 border-t border-line px-4 py-3 text-sm text-muted sm:px-5">
        <p>{estimate.explanation}</p>
        {estimate.citation ? <p>Rule: {estimate.citation}. Last checked {estimate.checked_on}.</p> : null}
      </div>
    </Panel>
  );
}

function Days({ report }: { report: TaxYearReport }) {
  const books = [...new Set(report.days.map((day) => day.sportsbook))];
  if (books.length === 0) return null;
  return (
    <Panel aria-labelledby="records-days">
      <PanelHeader id="records-days" title="Day by day" description="One row per day with a bet or a statement line." />
      <div className="divide-y divide-line">
        {books.map((book) => {
          const days = report.days.filter((day) => day.sportsbook === book);
          return (
            <details key={book} className="px-4 py-3 sm:px-5">
              <summary className="cursor-pointer font-medium">{book}: {days.length} {days.length === 1 ? "day" : "days"}</summary>
              <ScrollTable caption={`Days at ${book}`}>
                <thead>
                  <tr className="text-xs text-muted">
                    <th scope="col" className="px-3 py-2 text-left font-medium">Date</th>
                    <th scope="col" className={th}>Bets</th>
                    <th scope="col" className={th}>Winnings</th>
                    <th scope="col" className={th}>Losses</th>
                    <th scope="col" className={th}>Net</th>
                    <th scope="col" className={th}>Statement net</th>
                    <th scope="col" className="px-3 py-2 text-left font-medium">Comparison</th>
                  </tr>
                </thead>
                <tbody>
                  {days.map((day) => (
                    <tr key={day.date} className="border-t border-line">
                      <th scope="row" className="num px-3 py-2 text-left font-medium">{day.date}</th>
                      <td className={td}>{day.wagers}</td>
                      <td className={td}>{dollars(day.winnings)}</td>
                      <td className={td}>{dollars(day.losses)}</td>
                      <td className={td}>{dollars(day.net)}</td>
                      <td className={td}>{dollars(day.statement_net)}</td>
                      <td className="px-3 py-2 text-left">{dayStatusText(day.status)}</td>
                    </tr>
                  ))}
                </tbody>
              </ScrollTable>
            </details>
          );
        })}
      </div>
    </Panel>
  );
}

export default async function RecordsPage({ searchParams }: { searchParams: Promise<{ year?: string; tz?: string }> }) {
  await requireFlag("records_pack");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Records and tax" description={DESCRIPTION} />
        <Panel>
          <EmptyState
            title="Log in to see your records"
            action={
              <div className="flex gap-3">
                <ButtonLink href="/signup?next=/app/tracker/records">Create an account</ButtonLink>
                <ButtonLink href="/login?next=/app/tracker/records" variant="secondary">Log in</ButtonLink>
              </div>
            }
          >
            Records are built from the bets you track, and are private to your account.
          </EmptyState>
        </Panel>
      </>
    );
  }
  const params = await searchParams;
  const tz = isTimeZone(params.tz) ? params.tz : DEFAULT_TIME_ZONE;
  const [overview, entitlements] = await Promise.all([
    api<RecordsOverview>("/v1/records", { auth: true, query: { tz } }),
    api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null),
  ]);
  const asked = Number(params.year);
  const year = overview.tax_years.includes(asked) ? asked : overview.current_tax_year;
  const allowed = mayUse(entitlements, "records_pack");
  const back = (
    <ButtonLink href="/app/tracker" variant="secondary">
      Back to the tracker
    </ButtonLink>
  );

  let report: TaxYearReport | null = null;
  let failure: string | null = null;
  if (allowed) {
    try {
      report = await api<TaxYearReport>(`/v1/records/tax-years/${year}`, { auth: true, query: { tz }, timeoutMs: REPORT_TIMEOUT_MS });
    } catch (error) {
      failure = reportFailureText(error);
      if (failure === null) throw error;
    }
  }

  return (
    <>
      <PageHeader title="Records and tax" description={DESCRIPTION} actions={back} />
      {params.tz === undefined ? <DeviceTimeZone current={tz} /> : null}
      <div className="space-y-5">
        <YearAndZone overview={overview} year={year} tz={tz} />
        {!allowed ? (
          <Notice title="Records and tax is included with Premium.">You can still delete statements you imported before. Your records stay in your account export.</Notice>
        ) : null}
        {failure ? <Notice tone="error">{failure}</Notice> : null}
        {report ? (
          <>
            <Totals report={report} />
            {report.estimate ? <Estimate estimate={report.estimate} /> : null}
            <BySportsbook report={report} />
            <MissingPeriods report={report} />
            <Days report={report} />
            <Panel aria-labelledby="records-export">
              <PanelHeader id="records-export" title="Preparer packet" description="A PDF of this page and CSV files of the days and of every bet counted. Amounts are exactly the ones above." />
              <div className="p-4 sm:p-5">
                <RecordsExport year={year} tz={tz} />
              </div>
            </Panel>
          </>
        ) : null}
        <Panel aria-labelledby="records-import">
          <PanelHeader id="records-import" title="Statements" description="Import a sportsbook statement or another tracker's CSV to compare with your tracker. Importing never changes your bets." />
          <div className="p-4 sm:p-5">
            <RecordsImport overview={overview} allowed={allowed} />
          </div>
        </Panel>
      </div>
    </>
  );
}

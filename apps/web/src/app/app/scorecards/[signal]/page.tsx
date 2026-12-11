import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Schemas } from "@oddvex/types";
import { Price } from "@/components/app/odds-format";
import { PageHeader } from "@/components/app/page-header";
import { EmptyState, Notice, Panel, PanelHeader, Segmented } from "@/components/ui/primitives";
import { api, ApiError, withQuery } from "@/lib/api";
import { requireFlag } from "@/lib/flags";
import { formatLine, formatPercent, formatSignedPercent } from "@/lib/format";
import {
  beatCloseText,
  binLabel,
  closingReasonText,
  cursorParam,
  figureDetail,
  figureValue,
  formatScorecardTime,
  type Figure,
  type FigureKind,
  pickSeries,
  PLAN_REQUIRED_TEXT,
  QUIET_TEXT,
  resultText,
  seriesLabel,
  versionsText,
} from "@/lib/scorecards";

export const metadata: Metadata = { title: "Scorecard" };

type Index = Schemas["ScorecardIndexOut"];
type Detail = Schemas["ScorecardSeriesOut"];
type Page = Schemas["ScorecardRecordPageOut"];
type Summary = Schemas["ScorecardSummaryOut"];
type RecordOut = Schemas["ScorecardRecordOut"];

type Props = { params: Promise<{ signal: string }>; searchParams: Promise<{ series?: string; before?: string }> };

function PlanRequired() {
  return (
    <>
      <PageHeader title="Scorecard" />
      <Notice tone="second" title="Not in your plan">
        {PLAN_REQUIRED_TEXT} <Link href="/pricing">See the plans</Link>
      </Notice>
    </>
  );
}

function FigureRow({ label, figure, kind, summary, digits = 2, note }: { label: string; figure: Figure; kind: FigureKind; summary: Summary; digits?: number; note?: string }) {
  return (
    <div className="px-4 py-3 sm:px-5">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-0.5">
        <span className="num text-lg font-semibold">{figureValue(figure, kind, digits)}</span>
        <span className="block text-sm text-muted">{figureDetail(figure, kind, { records: summary.min_sample, games: summary.min_games }, summary.confidence_level, digits)}</span>
        {note ? <span className="mt-1 block text-sm text-muted">{note}</span> : null}
      </dd>
    </div>
  );
}

function lineText(record: RecordOut): string {
  if (record.line === null || record.line === undefined) return "";
  return formatLine(record.line, { signed: record.market === "spread" });
}

function Records({ page, signal, seriesId, before }: { page: Page; signal: string; seriesId: number; before: number | undefined }) {
  if (page.records.length === 0) {
    return <EmptyState title="No records yet">{before ? "There are no older records." : "This series has no records yet."}</EmptyState>;
  }
  return (
    <>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Records table, scrolls sideways">
        <table className="w-full text-sm">
          <caption className="sr-only">Value flag records, newest first: flagged price, consensus and edge at the flag, comparison with the closing line, and result</caption>
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Flagged</th>
              <th scope="col" className="px-2 py-2 text-left font-medium">Game and outcome</th>
              <th scope="col" className="px-2 py-2 text-left font-medium">Price</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Consensus</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Edge at the flag</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Closing probability</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">CLV</th>
              <th scope="col" className="px-2 py-2 text-left font-medium">Beat the close</th>
              <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Result</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {page.records.map((record) => (
              <tr key={record.id}>
                <td className="whitespace-nowrap px-4 py-2 sm:px-5">{formatScorecardTime(record.flagged_at)}</td>
                <td className="px-2 py-2">
                  <span className="block">
                    {record.event.away_team.name} at {record.event.home_team.name}
                  </span>
                  <span className="block text-muted">
                    {record.outcome_name} {lineText(record)} ({record.market})
                  </span>
                </td>
                <td className="whitespace-nowrap px-2 py-2">
                  <Price price={record.price} /> <span className="text-muted">at {record.sportsbook.name}</span>
                </td>
                <td className="num px-2 py-2 text-right">
                  {formatPercent(record.consensus_probability)} <span className="block text-xs text-muted">{record.books_in_consensus} books</span>
                </td>
                <td className="num px-2 py-2 text-right">{formatSignedPercent(record.edge, 2)}</td>
                <td className="num px-2 py-2 text-right">{record.closing_probability === null || record.closing_probability === undefined ? "None" : formatPercent(record.closing_probability)}</td>
                <td className="num px-2 py-2 text-right">{record.clv === null || record.clv === undefined ? "None" : formatSignedPercent(record.clv, 2)}</td>
                <td className="px-2 py-2">
                  {beatCloseText(record.beat_close)}
                  {record.closing_reason ? <span className="block text-xs text-muted">{closingReasonText(record.closing_reason)}</span> : null}
                </td>
                <td className="px-4 py-2 sm:px-5">{resultText(record.result)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {page.next_before ? (
        <div className="border-t border-line px-4 py-3 sm:px-5">
          <Link href={withQuery(`/app/scorecards/${signal}`, { series: seriesId, before: page.next_before })} className="inline-flex min-h-11 items-center text-sm font-medium underline decoration-line-strong underline-offset-4 hover:decoration-ink">
            Show older records
          </Link>
        </div>
      ) : null}
    </>
  );
}

/** One signal's scorecard (F12): figures, calibration, abstentions, limits and records. */
export default async function ScorecardPage({ params, searchParams }: Props) {
  await requireFlag("open_scorecards");
  const signal = (await params).signal;
  const query = await searchParams;
  let index: Index;
  try {
    index = await api<Index>("/v1/scorecards");
  } catch (error) {
    if (error instanceof ApiError && error.status === 403 && error.code === "plan_required") return <PlanRequired />;
    throw error;
  }
  const entry = index.signals.find((s) => s.key === signal);
  if (!entry) notFound();
  const series = pickSeries(entry.series, query.series);
  if (!series) {
    return (
      <>
        <PageHeader title={entry.name} description={entry.description} />
        <EmptyState title="No records yet">Records appear about two days after scoring starts: a game is scored once its final score is in.</EmptyState>
      </>
    );
  }
  const before = cursorParam(query.before);
  const base = `/v1/scorecards/${encodeURIComponent(signal)}/series/${series.id}`;
  const [detail, page] = await Promise.all([api<Detail>(base), api<Page>(`${base}/records`, { query: { before, limit: 50 } })]);
  const summary = detail.summary;
  const quiet = summary === null || summary === undefined;
  const abstentions = detail.abstentions;
  const abstentionRows: [string, number][] = [
    ["Games scored", abstentions.games_scored],
    ["Games never seen in progress", abstentions.games_no_live_capture],
    ["Games still listed as upcoming after 72 hours", abstentions.games_listed_upcoming],
    ["Games whose snapshots were pruned first", abstentions.games_archive_pruned],
    ["Games whose snapshots could not be read", abstentions.games_error],
    ["Scored games without a closing capture", abstentions.games_without_closing],
    ["Scored games without a final score", abstentions.games_without_final],
    ["Scored games with a gap between captures", abstentions.games_with_capture_gaps],
    ["Pregame captures read", abstentions.captures_read],
    ["Older pregame captures not read", abstentions.captures_skipped],
    ["Outcome comparisons", abstentions.outcome_checks],
    ["Comparisons skipped: fewer than 2 other books", abstentions.outcome_abstentions],
    ["Flags beyond 24 a game", abstentions.flags_over_cap],
    ["Flags whose calculation refused", abstentions.flag_errors],
  ];

  return (
    <>
      <PageHeader title={entry.name} description={entry.description} />
      <div className="mb-5 space-y-3">
        {entry.series.length > 1 ? (
          <Segmented
            label="Series"
            current={String(series.id)}
            options={entry.series.map((s) => ({ value: String(s.id), label: seriesLabel(s), href: withQuery(`/app/scorecards/${signal}`, { series: s.id }) }))}
          />
        ) : null}
        <p className="text-sm text-muted">
          {seriesLabel(series)}, recorded under {versionsText(series)}. Started {formatScorecardTime(series.started_at)}
          {detail.as_of ? `; figures as of the game scored ${formatScorecardTime(detail.as_of)}` : ""}.
        </p>
        <Notice tone="warn" title="Preview data">
          {detail.data_mode === "synthetic"
            ? "This preview runs on synthetic data: every book is the same model plus a margin and noise, so no record here reflects a real price."
            : "This preview replays past games with simulated books, so no record here reflects a real price."}
        </Notice>
        {quiet ? (
          <Notice tone="second" title="Quiet Mode">
            {QUIET_TEXT}
          </Notice>
        ) : null}
      </div>

      <div className="space-y-5">
        {summary ? (
          <>
            <Panel aria-labelledby="close-heading">
              <PanelHeader id="close-heading" title="Compared with the closing line" description={`${summary.records} records in ${summary.games} games`} />
              <dl className="grid divide-y divide-line sm:grid-cols-2 sm:divide-y-0">
                <FigureRow label="Mean closing line value" figure={summary.mean_clv} kind="signed" summary={summary} />
                <FigureRow label="Share that beat the closing line" figure={summary.beat_close_rate} kind="rate" summary={summary} digits={1} />
              </dl>
              <p className="border-t border-line px-4 py-3 text-sm text-muted sm:px-5">
                Results: {summary.results.won} won, {summary.results.lost} lost, {summary.results.push} push, {summary.results.no_result} without a result. Without a closing line: {summary.records_without_close.no_closing_capture} with no capture close enough to the start,{" "}
                {summary.records_without_close.line_not_quoted_at_close} whose line was not quoted at the close, {summary.records_without_close.too_few_books_at_close} quoted by fewer than 2 books at the close.
              </p>
            </Panel>

            <Panel aria-labelledby="calibration-heading">
              <PanelHeader id="calibration-heading" title="Calibration" description="How often the flagged outcome won, by the consensus probability at the flag." />
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Calibration table, scrolls sideways">
                <table className="w-full text-sm">
                  <caption className="sr-only">Calibration: consensus probability at the flag against the share of decided records that won</caption>
                  <thead className="text-muted">
                    <tr className="border-b border-line">
                      <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Consensus probability</th>
                      <th scope="col" className="px-2 py-2 text-right font-medium">Records</th>
                      <th scope="col" className="px-2 py-2 text-right font-medium">Mean consensus</th>
                      <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">Share won</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {summary.calibration.map((bin) => (
                      <tr key={bin.low}>
                        <th scope="row" className="px-4 py-2 text-left font-normal sm:px-5">
                          {binLabel(bin.low, bin.high)}
                        </th>
                        <td className="num px-2 py-2 text-right">
                          {bin.sample_size} in {bin.games} {bin.games === 1 ? "game" : "games"}
                        </td>
                        <td className="num px-2 py-2 text-right">{bin.mean_predicted === null || bin.mean_predicted === undefined ? "None" : formatPercent(bin.mean_predicted)}</td>
                        <td className="num px-4 py-2 text-right sm:px-5">
                          {figureValue({ sample_size: bin.sample_size, games: bin.games, value: bin.observed_rate ?? null, ci_low: bin.ci_low ?? null, ci_high: bin.ci_high ?? null }, "rate", 1)}
                          <span className="block text-xs text-muted">
                            {figureDetail({ sample_size: bin.sample_size, games: bin.games, value: bin.observed_rate ?? null, ci_low: bin.ci_low ?? null, ci_high: bin.ci_high ?? null }, "rate", { records: summary.min_sample, games: summary.min_games }, summary.confidence_level, 1)}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel aria-labelledby="edge-heading">
              <PanelHeader id="edge-heading" title="Edge as estimated at the flag" />
              <dl>
                <FigureRow
                  label="Mean edge at the flag"
                  figure={summary.mean_edge_at_flag}
                  kind="signed"
                  summary={summary}
                  note="This is the method's own estimate when it flagged the price. Flags are chosen because it is above zero, so it is not a measured return."
                />
              </dl>
            </Panel>
          </>
        ) : null}

        <Panel aria-labelledby="abstentions-heading">
          <PanelHeader id="abstentions-heading" title="What was considered but not scored" />
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Coverage table, scrolls sideways">
            <table className="w-full text-sm">
              <caption className="sr-only">Games, captures and comparisons the scorecard considered, and those it did not score</caption>
              <thead className="sr-only">
                <tr>
                  <th scope="col">What</th>
                  <th scope="col">Count</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {abstentionRows.map(([label, count]) => (
                  <tr key={label}>
                    <th scope="row" className="px-4 py-2 text-left font-normal sm:px-5">
                      {label}
                    </th>
                    <td className="num px-4 py-2 text-right sm:px-5">{count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel aria-labelledby="method-heading">
          <PanelHeader id="method-heading" title="Method and limits" />
          <div className="space-y-3 px-4 py-3 text-sm sm:px-5">
            <p>{detail.method}</p>
            <p>{detail.scoring}</p>
            <ul className="list-disc space-y-1 pl-5 text-muted">
              {detail.limits.map((limit) => (
                <li key={limit}>{limit}</li>
              ))}
            </ul>
            <p>
              <Link href="/methodology">Methodology</Link>
            </p>
          </div>
        </Panel>

        {!quiet ? (
          <Panel aria-labelledby="records-heading">
            <PanelHeader id="records-heading" title="Records" description="Newest first. Written once, after the game, and never changed." />
            <Records page={page} signal={signal} seriesId={series.id} before={before} />
          </Panel>
        ) : null}
      </div>
    </>
  );
}

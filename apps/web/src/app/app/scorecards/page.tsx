import type { Metadata } from "next";
import Link from "next/link";
import type { Schemas } from "@oddvex/types";
import { PageHeader } from "@/components/app/page-header";
import { Badge, EmptyState, Notice, Panel, PanelHeader } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { requireFlag } from "@/lib/flags";
import { formatScorecardTime, PLAN_REQUIRED_TEXT, seriesLabel, versionsText } from "@/lib/scorecards";

export const metadata: Metadata = { title: "Scorecards" };

type Index = Schemas["ScorecardIndexOut"];

/** Open scorecards (F12): every scored signal and its series. Behind `open_scorecards`. */
export default async function ScorecardsPage() {
  await requireFlag("open_scorecards");
  let index: Index;
  try {
    index = await api<Index>("/v1/scorecards");
  } catch (error) {
    if (error instanceof ApiError && error.status === 403 && error.code === "plan_required") {
      return (
        <>
          <PageHeader title="Scorecards" />
          <Notice tone="second" title="Not in your plan">
            {PLAN_REQUIRED_TEXT} <Link href="/pricing">See the plans</Link>
          </Notice>
        </>
      );
    }
    throw error;
  }

  return (
    <>
      <PageHeader
        title="Scorecards"
        description="A public record of every value flag from the snapshot archive, and how each flagged price compared with the closing line. A description of the past, not a prediction."
      />
      <div className="mb-5">
        <Notice tone="warn" title="Preview data">
          {index.data_mode === "synthetic"
            ? "This preview runs on synthetic data: every book is the same model plus a margin and noise, so no record here reflects a real price."
            : "This preview replays past games with simulated books, so no record here reflects a real price."}
        </Notice>
      </div>
      <div className="space-y-5">
        {index.signals.map((signal) => (
          <Panel key={signal.key} aria-labelledby={`signal-${signal.key}`}>
            <PanelHeader id={`signal-${signal.key}`} title={signal.name} description={signal.description} />
            {signal.series.length === 0 ? (
              <EmptyState title="No records yet">
                Records appear about two days after scoring starts: a game is scored once its final score is in.
              </EmptyState>
            ) : (
              <ul className="divide-y divide-line">
                {signal.series.map((series) => (
                  <li key={series.id} className="px-4 py-3 sm:px-5">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`/app/scorecards/${signal.key}?series=${series.id}`} className="font-medium underline decoration-line-strong underline-offset-4 hover:decoration-ink">
                        {seriesLabel(series)}
                      </Link>
                      {series.full ? <Badge>Full: no new games</Badge> : null}
                    </div>
                    <p className="mt-1 text-sm text-muted">
                      {series.records} {series.records === 1 ? "record" : "records"} in {series.games_with_records} {series.games_with_records === 1 ? "game" : "games"}, {series.games_considered} {series.games_considered === 1 ? "game" : "games"} considered.
                      {" "}Started {formatScorecardTime(series.started_at)}
                      {series.as_of ? `; last game scored ${formatScorecardTime(series.as_of)}` : ""}.
                    </p>
                    <p className="mt-1 text-xs text-muted">Recorded under {versionsText(series)}.</p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        ))}
      </div>
    </>
  );
}

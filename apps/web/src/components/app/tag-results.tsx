/**
 * Results by tag (F15): one table, on the analytics page or (when `tracker_analytics` is off)
 * on the tags page, never both. Rows come in the API's order (tag name); there is no sort and
 * no "best tag". Every figure is the API's, wrapped for Tap to Explain (`source: tag_results`);
 * counts are marked as counts.
 */
import { Explainable, ExplainExempt, ExplainScope } from "@/components/app/explain";
import { Panel, PanelHeader } from "@/components/ui/primitives";
import { clvCount, NO_SPREAD, notEnoughData, RESULTS_FAILED, roiCount, unpricedText } from "@/lib/bet-tags";
import { formatDateTime, formatSignedPercent } from "@/lib/format";
import type { TagResults as Results, TagResultRow } from "@/lib/types";

function Figure({ path, shown, label, text }: { path: string; shown: unknown; label: string; text: string }) {
  return (
    <Explainable path={path} shown={shown} label={label} text={text}>
      {text}
    </Explainable>
  );
}

function Count({ children }: { children: React.ReactNode }) {
  return <ExplainExempt reason="count">{children}</ExplainExempt>;
}

function RoiCell({ row, at, min }: { row: TagResultRow; at: string; min: number }) {
  if (row.status !== "ok" || row.roi === null || row.roi === undefined) {
    return <Count>{notEnoughData(row, min)}</Count>;
  }
  return (
    <>
      <span className="num font-medium">
        <Figure path={`${at}.roi`} shown={row.roi} label={`${row.name} ROI`} text={formatSignedPercent(row.roi)} />
      </span>
      <span className="block text-xs text-muted">
        <Count>{roiCount(row.counted)}</Count>
      </span>
    </>
  );
}

function RangeCell({ row, at }: { row: TagResultRow; at: string }) {
  if (row.status !== "ok") return <span className="text-muted">Not shown</span>;
  if (row.interval_status === "no_spread" || row.roi_low === null || row.roi_low === undefined || row.roi_high === null || row.roi_high === undefined) {
    return <span className="text-sm text-muted">{NO_SPREAD}</span>;
  }
  return (
    <span className="num">
      <Figure path={`${at}.roi_low`} shown={row.roi_low} label={`${row.name} range, low`} text={formatSignedPercent(row.roi_low)} /> to{" "}
      <Figure path={`${at}.roi_high`} shown={row.roi_high} label={`${row.name} range, high`} text={formatSignedPercent(row.roi_high)} />
    </span>
  );
}

function ClvCell({ row, at }: { row: TagResultRow; at: string }) {
  if (row.clv_status !== "ok" || row.avg_clv === null || row.avg_clv === undefined) {
    return (
      <span className="text-muted">
        <Count>{row.clv_sample === 0 ? "No closing prices recorded" : `Not enough data (${row.clv_sample} with a closing price)`}</Count>
      </span>
    );
  }
  return (
    <>
      <span className="num font-medium">
        <Figure path={`${at}.avg_clv`} shown={row.avg_clv} label={`${row.name} average CLV`} text={formatSignedPercent(row.avg_clv)} />
      </span>
      <span className="block text-xs text-muted">
        <Count>{clvCount(row.clv_sample)}</Count>
      </span>
    </>
  );
}

export function TagResults({ results }: { results: Results }) {
  const min = results.min_settled_bets;
  return (
    <ExplainScope carrier="tag_results" source={{ kind: "tag_results" }}>
      <Panel aria-labelledby="tag-results-heading">
        <PanelHeader
          id="tag-results-heading"
          title="Results by tag"
          description={
            <>
              As of <time dateTime={results.as_of}>{formatDateTime(results.as_of)}</time>. In tag name order.
            </>
          }
        />
        {results.tags.length === 0 ? (
          <p className="px-5 py-6 text-sm text-muted">No tags yet.</p>
        ) : (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Results by tag, scrolls sideways">
            <table className="w-full min-w-[40rem] border-collapse text-sm">
              <caption className="sr-only">Results by tag: ROI, its 95% range and average closing line value</caption>
              <thead>
                <tr className="text-xs text-muted">
                  <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Tag</th>
                  <th scope="col" className="px-2 py-2 text-left font-medium">ROI</th>
                  <th scope="col" className="px-2 py-2 text-left font-medium">95% range</th>
                  <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Average CLV</th>
                </tr>
              </thead>
              <tbody>
                {results.tags.map((row, index) => {
                  const at = `tags[${index}]`;
                  return (
                    <tr key={row.tag_id} className="border-t border-line align-top" data-testid="tag-result-row">
                      <th scope="row" className="px-4 py-2.5 text-left font-medium sm:px-5">
                        <ExplainExempt reason="identifier">{row.name}</ExplainExempt>
                        {row.unpriced > 0 ? (
                          <span className="block text-xs font-normal text-muted">
                            <Count>{unpricedText(row.unpriced)}</Count>
                          </span>
                        ) : null}
                      </th>
                      <td className="px-2 py-2.5"><RoiCell row={row} at={at} min={min} /></td>
                      <td className="px-2 py-2.5"><RangeCell row={row} at={at} /></td>
                      <td className="px-4 py-2.5 sm:px-5"><ClvCell row={row} at={at} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="border-t border-line px-4 py-3 text-xs text-muted sm:px-5">{results.note}</p>
      </Panel>
    </ExplainScope>
  );
}

/** In place of the results by tag when their read failed: one short line; the rest of the page stays. */
export function TagResultsFailed() {
  return <p className="text-sm text-muted" role="status">{RESULTS_FAILED}</p>;
}

import { formatDateTime } from "@/lib/format";
import { trendStressText, type TrendStress } from "@/lib/trend-stress";

/**
 * The trend stress test (F10) under the hit rate: a native disclosure whose summary is the API's verdict in words.
 * Renders nothing when the answer has no `trend_stress` member (flag off, parameter not sent) or an unknown verdict.
 */
export function TrendStressPanel({ stress }: { stress?: TrendStress | null }) {
  if (!stress) return null;
  const text = trendStressText(stress, formatDateTime(stress.as_of));
  if (!text) return null;
  return (
    <details className="rounded-cell border border-line" data-testid="trend-stress">
      <summary className="min-h-11 cursor-pointer px-3 py-2.5 text-sm">
        <span className="font-medium">Trend stress test: </span>
        {text.summary}
      </summary>
      <div className="space-y-3 border-t border-line px-3 py-3 text-sm">
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Trend stress table, scrolls sideways">
          <table className="w-full min-w-[22rem] border-collapse">
            <caption className="sr-only">Recent games beside all logged games</caption>
            <thead>
              <tr className="text-xs text-muted">
                <th scope="col" className="py-1.5 pr-2 text-left font-medium">Sample</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">Over</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">Games</th>
                <th scope="col" className="py-1.5 pl-2 text-right font-medium">Rate</th>
              </tr>
            </thead>
            <tbody>
              {text.rows.map((row) => (
                <tr key={row.label} className="border-t border-line">
                  <th scope="row" className="py-1.5 pr-2 text-left font-normal">{row.label}</th>
                  <td className="num px-2 py-1.5 text-right">{row.over}</td>
                  <td className="num px-2 py-1.5 text-right">{row.games}</td>
                  <td className="num py-1.5 pl-2 text-right">{row.rate}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {text.lines.map((line) => (
          <p key={line}>{line}</p>
        ))}
        <p className="text-muted">{text.rule}</p>
        <p className="text-xs text-muted">{text.footer}</p>
      </div>
    </details>
  );
}

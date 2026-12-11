import type { Schemas } from "@oddvex/types";
import { STRESS_COLUMNS, stressFooter, stressLines, stressSummary } from "@/lib/consensus-stress";

type Row = Schemas["ValueRowOut"];

/**
 * The consensus stress test of one value row (F09): which books fed the comparison, how old each quote was,
 * and the comparison without each book. A native disclosure, so it opens by keyboard and screen reader without
 * script. Renders nothing when the API sent no `stress` (flag off, or not asked). Its table is wider than a cell, so
 * the value table gives it a full-width row of its own; it never goes inside another table's cell, where it would
 * widen that column. The table scrolls sideways inside its own box when the space is narrower than the table.
 */
export function ConsensusStress({ row, idPrefix }: { row: Row; idPrefix: string }) {
  const stress = row.stress;
  const summary = stressSummary(row);
  if (!stress || summary === null) return null;
  const lines = stressLines(stress);
  return (
    <details className="mt-2 text-left text-sm font-normal" data-testid="consensus-stress">
      <summary className="min-h-11 cursor-pointer py-2 underline decoration-line-strong underline-offset-4">
        <span className="font-medium">Stress test: </span>
        {summary}
      </summary>
      <div className="relative mt-2 overflow-x-auto" tabIndex={0} role="region" aria-label={`Stress test, ${row.outcome_name}`}>
        <table className="w-full min-w-[40rem] border-collapse text-xs" aria-describedby={`${idPrefix}-footer`}>
          <caption className="sr-only">
            {`The comparison for ${row.outcome_name} recomputed without each book in turn`}
          </caption>
          <thead>
            <tr className="text-left text-muted">
              {STRESS_COLUMNS.map((column) => (
                <th key={column} scope="col" className="px-2 py-1.5 font-medium">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.key} className="border-t border-line align-top">
                <th scope="row" className="px-2 py-1.5 text-left font-medium">
                  {line.book}
                </th>
                <td className="px-2 py-1.5">{line.role}</td>
                <td className="num px-2 py-1.5">{line.age}</td>
                <td className="num px-2 py-1.5">{line.noVig}</td>
                <td className="px-2 py-1.5">{line.bestWithout}</td>
                <td className="num px-2 py-1.5">{line.consensusWithout}</td>
                <td className="px-2 py-1.5">
                  <span className="num">{line.edgeWithout}</span>
                  {line.note ? <span className="block font-medium">{line.note}</span> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p id={`${idPrefix}-footer`} className="mt-2 text-xs text-muted">
        {stressFooter(stress)}
      </p>
    </details>
  );
}

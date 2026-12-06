"use client";

import { useState } from "react";
import { TextArea } from "@/components/app/community/text-area";
import { Price } from "@/components/app/odds-format";
import { Badge, Button, Field, Notice, Panel, PanelHeader } from "@/components/ui/primitives";
import { clientApi, ClientApiError } from "@/lib/client-api";
import {
  answerSummary,
  costText,
  combinedCaption,
  combinedReasonText,
  draftReady,
  fairCaption,
  ignoredLines,
  legGame,
  legTitle,
  MAX_SLIP_CHARS,
  missingForLog,
  placedAtFromInput,
  slipRequest,
  type CheckedLeg,
  type SlipCheck,
} from "@/lib/check-slip";
import { formatLine } from "@/lib/format";

/**
 * Check My Bet (F01): paste a slip, see each leg's fair price, the best price and the cost of
 * the offered price, or why a leg cannot be priced. `archive` is the `snapshot_archive` flag:
 * the "When did you place it?" input exists only while it is on.
 */
export function CheckSlip({ archive }: { archive: boolean }) {
  const [text, setText] = useState("");
  const [placed, setPlaced] = useState("");
  const [result, setResult] = useState<SlipCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [logged, setLogged] = useState<string | null>(null);

  async function check() {
    if (!text.trim()) return setError("Paste or type your slip first.");
    if (text.length > MAX_SLIP_CHARS) return setError(`A slip may have at most ${MAX_SLIP_CHARS} characters.`);
    setBusy(true);
    setError(null);
    setLogged(null);
    try {
      const placedAt = archive ? placedAtFromInput(placed) : null;
      setResult(await clientApi<SlipCheck>("/v1/check-my-bet", { body: slipRequest(text, placedAt) }));
    } catch (caught) {
      setResult(null);
      setError(caught instanceof ClientApiError ? caught.message : "The slip could not be checked.");
    } finally {
      setBusy(false);
    }
  }

  async function logBet() {
    if (!result || !draftReady(result)) return;
    setBusy(true);
    try {
      await clientApi("/v1/bets", { body: result.log_draft });
      setLogged("The bet is in your tracker.");
    } catch (caught) {
      setLogged(caught instanceof ClientApiError ? caught.message : "The bet could not be logged.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_1.2fr]">
      <Panel aria-labelledby="slip-heading">
        <PanelHeader id="slip-heading" title="Your slip" description="One leg per line. You can add the stake and the sportsbook, as on the slip." />
        <div className="space-y-4 p-4 sm:p-5">
          <TextArea
            id="slip-text"
            label="Slip"
            max={MAX_SLIP_CHARS}
            value={text}
            rows={8}
            placeholder={"Team name -3.5 -110 vs Other team\nStake $20\nBook: Northline"}
            onChange={(event) => setText(event.target.value)}
          />
          {archive ? (
            <Field
              id="slip-placed-at"
              label="When did you place it?"
              type="datetime-local"
              hint="Optional, in your local time. With a time, prices come from OddVex's snapshot archive as of that time."
              value={placed}
              onChange={(event) => setPlaced(event.target.value)}
            />
          ) : null}
          <Button type="button" onClick={check} disabled={busy}>
            Check slip
          </Button>
          {error ? <Notice tone="error">{error}</Notice> : null}
        </div>
      </Panel>

      <Panel aria-labelledby="check-heading">
        <PanelHeader id="check-heading" title="Check" description={result ? answerSummary(result) : undefined} />
        <div className="space-y-4 p-4 sm:p-5" aria-live="polite">
          {!result ? (
            <p className="py-6 text-center text-sm text-muted">Each leg&apos;s fair price, best price and cost appear here.</p>
          ) : (
            <SlipAnswer result={result} onLog={logBet} logged={logged} busy={busy} />
          )}
        </div>
      </Panel>
    </div>
  );
}

/** The answer to one checked slip (exported so a test can render it). */
export function SlipAnswer({ result, onLog, logged, busy }: { result: SlipCheck; onLog: () => void; logged: string | null; busy: boolean }) {
  const missing = missingForLog(result);
  const ignored = ignoredLines(result);
  const combinedNote = combinedCaption(result);
  return (
    <>
      <ol className="space-y-3" aria-label="Legs">
        {result.legs.map((leg) => (
          <LegCard key={leg.position} leg={leg} />
        ))}
      </ol>
      {ignored.length ? (
        <section aria-labelledby="ignored-heading" className="text-sm text-muted">
          <h3 id="ignored-heading" className="font-medium">
            Lines not read as legs
          </h3>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {ignored.map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {result.combined ? (
        <section aria-labelledby="combined-heading" className="rounded-cell border border-line p-3">
          <h3 id="combined-heading" className="font-medium">
            Combined
          </h3>
          {result.combined.status === "priced" && result.combined.fair ? (
            <dl className="mt-2 grid grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-muted">Fair price</dt>
                <dd className="num font-medium">
                  <Price price={result.combined.fair.price} />
                  {combinedNote ? <span className="block font-sans text-xs font-normal text-muted">{combinedNote}</span> : null}
                </dd>
              </div>
              {result.combined.offered ? (
                <div>
                  <dt className="text-muted">Offered</dt>
                  <dd className="num font-medium">
                    <Price price={result.combined.offered} />
                  </dd>
                </div>
              ) : null}
              <Cost cost={result.combined.cost_per_100} />
            </dl>
          ) : (
            <p className="mt-1 text-sm text-muted">{combinedReasonText(result)}</p>
          )}
        </section>
      ) : null}
      <p className="text-xs text-muted">{result.caveat}</p>
      {draftReady(result) ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="secondary" onClick={onLog} disabled={busy}>
            Log to tracker
          </Button>
          {logged ? <span className="text-sm text-muted">{logged}</span> : null}
        </div>
      ) : missing.length ? (
        <p className="text-sm text-muted">To log this bet to your tracker, the slip needs {missing.join(", ")}.</p>
      ) : null}
    </>
  );
}

/** The cost per $100 as its own term and description, so the list holds only dt/dd groups. */
function Cost({ cost }: { cost: number | null | undefined }) {
  const text = costText(cost);
  if (!text) return null;
  return (
    <div className="col-span-2">
      <dt className="sr-only">Cost</dt>
      <dd className="text-muted">{text}</dd>
    </div>
  );
}

function BookPrice({ label, book }: { label: string; book: CheckedLeg["best_overall"] }) {
  if (!book) return null;
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="num font-medium">
        <Price price={book.price} />
        {book.line !== null && book.line !== undefined ? <span className="ml-1 text-muted">{formatLine(book.line)}</span> : null}
        <span className="ml-1 font-sans text-xs text-muted">{book.sportsbook.name}</span>
      </dd>
    </div>
  );
}

function LegCard({ leg }: { leg: CheckedLeg }) {
  const game = legGame(leg);
  const caption = fairCaption(leg);
  return (
    <li className="rounded-cell border border-line p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium">{legTitle(leg)}</p>
          {game ? <p className="text-xs text-muted">{game}</p> : null}
        </div>
        {leg.status === "priced" ? <Badge tone="accent">Priced</Badge> : <Badge tone="warn">Cannot price</Badge>}
      </div>
      {leg.status === "priced" && leg.fair ? (
        <dl className="mt-2 grid grid-cols-2 gap-3 text-sm">
          <div>
            <dt className="text-muted">Fair price</dt>
            <dd className="num font-medium">
              <Price price={leg.fair.price} />
              {caption ? <span className="block font-sans text-xs font-normal text-muted">{caption}</span> : null}
            </dd>
          </div>
          {leg.offered ? (
            <div>
              <dt className="text-muted">Your price</dt>
              <dd className="num font-medium">
                <Price price={leg.offered} />
              </dd>
            </div>
          ) : null}
          <BookPrice label="Best price" book={leg.best_overall} />
          <BookPrice label="Best at your books" book={leg.best_at_your_books} />
          <Cost cost={leg.cost_per_100} />
        </dl>
      ) : (
        <p className="mt-1 text-sm text-muted">{leg.reason_text}</p>
      )}
    </li>
  );
}

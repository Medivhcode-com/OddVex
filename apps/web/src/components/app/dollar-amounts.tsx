import clsx from "clsx";
import { carriesDollars, DOLLAR_CAPTION, dollarLines, type Dollars } from "@/lib/dollar-view";

/**
 * Dollar View (F06): one price restated per $100, as the API computed it. Renders nothing when the answer carries no
 * restatement (the setting is off, or the feature is), so a screen looks exactly as before. Everything is text: no
 * colour carries meaning, and a screen reader reads the same words.
 */
export function DollarAmounts({
  dollars,
  fairPrice = false,
  showBasis = true,
  className,
}: {
  dollars: Dollars | null | undefined;
  /** The fair price itself (a consensus or no-vig fair price): its cost is 0 by definition and is not printed. */
  fairPrice?: boolean;
  /** Print what the fair price is. A table prints it once, in its consensus row, instead of in every cell. */
  showBasis?: boolean;
  className?: string;
}) {
  if (!dollars) return null;
  const lines = dollarLines(dollars, { fairPrice });
  return (
    <span className={clsx("mt-0.5 block text-[0.6875rem] leading-4 text-muted", className)} data-testid="dollar-amounts">
      <span className="num block text-ink">{lines.riskWin}</span>
      {lines.cost ? <span className="block">{lines.cost}</span> : null}
      {showBasis && lines.basis ? <span className="block">{lines.basis}</span> : null}
    </span>
  );
}

/** The page caption, shown only when the answer actually carries dollar amounts. */
export function DollarCaption({ answer, className }: { answer: unknown; className?: string }) {
  if (!carriesDollars(answer)) return null;
  return (
    <p className={clsx("text-xs text-muted", className)} data-testid="dollar-caption">
      {DOLLAR_CAPTION}
    </p>
  );
}

/** What the fair price of a table is, printed once under it (its cells leave it out). */
export function DollarBasis({ dollars, className }: { dollars: Dollars | null | undefined; className?: string }) {
  const basis = dollars ? dollarLines(dollars).basis : null;
  if (!basis) return null;
  return (
    <p className={clsx("text-xs text-muted", className)} data-testid="dollar-basis">
      {basis}
    </p>
  );
}

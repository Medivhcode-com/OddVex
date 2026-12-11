"use client";

/**
 * Tap to Explain (F07). Every number on the odds, value, prop and tracker screens and the
 * calculators is an `Explainable`: activating it opens the API's explanation of that exact
 * figure (method, version, two plain lines, formula, recorded inputs, data time, source
 * books). The dialog renders the API's answer and the value the screen shows; it does no
 * arithmetic.
 *
 * - Market screens: without provenance in hand the figure is a link to the same page with
 *   `?explain=<id>`. The page then fetches its data with `provenance=true`, wraps each carrier
 *   in an `ExplainScope`, shows the `ExplainBanner` and leaves out live refresh; the figure with
 *   that id opens on mount. When no figure on the page has that id (its numbers moved between the
 *   two loads), the banner says so (`ExplainMissing`).
 * - The tracker: the server rebuilds the figure (`POST /v1/bets/explain`); no reload.
 * - Calculators: the first tap sends the same request again with `provenance=true`.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { Price, PriceNote, useDisplayMode, useOddsFormat } from "@/components/app/odds-format";
import { clientApi, ClientApiError } from "@/lib/client-api";
import { formatDateTime, formatPrice, priceNote } from "@/lib/format";
import {
  bannerText,
  EXPLAIN_HINT,
  explainErrorMessage,
  explainHref,
  explainId,
  FIGURE_GONE,
  figurePresence,
  type Explanation,
  type ExplainSource,
  type FigurePresence,
  type Provenance,
  type WhyRule,
} from "@/lib/explain";

type Root = {
  /** The `tap_to_explain` flag is on. */
  enabled: boolean;
  /** The id in `?explain=`, or null while explanation mode is off. */
  open: string | null;
  /** The page's own path and query, for the links of explanation mode. */
  base: string;
  /** Whether a figure with the id in `?explain=` is on the page. */
  presence: FigurePresence;
};
const RootContext = createContext<Root>({ enabled: false, open: null, base: "/", presence: figurePresence() });

/** A calculator answer: the request that produced it, sent again with `provenance=true`. */
export type CalcSource = { kind: "calc"; endpoint: string; body: unknown };
type Source = ExplainSource | CalcSource;
type Scope = { carrier: string; source: Source | null };
const ScopeContext = createContext<Scope | null>(null);

export function ExplainRoot({ enabled, open, base, children }: { enabled: boolean; open: string | null; base: string; children: ReactNode }) {
  // One check per id. The page stays mounted when only its query changes (a filter link drops `explain`, Back brings
  // it back), so a new id gets a new check, adjusted while rendering as React recommends for a changed prop.
  const [held, setHeld] = useState(() => ({ open, presence: figurePresence() }));
  let presence = held.presence;
  if (held.open !== open) {
    const next = { open, presence: figurePresence() };
    setHeld(next);
    presence = next.presence;
  }
  // React runs effects children first: by the time this one runs, every figure for this id has added itself.
  useEffect(() => presence.settle(), [presence]);
  return <RootContext.Provider value={{ enabled, open, base, presence }}>{children}</RootContext.Provider>;
}

/**
 * The object holding the figures inside: its stable carrier id and where its explanations
 * come from (its provenance in explanation mode, a tracker source, a calculator request).
 */
export function ExplainScope({ carrier, source, children }: { carrier: string; source: Source | null; children: ReactNode }) {
  return <ScopeContext.Provider value={{ carrier, source }}>{children}</ScopeContext.Provider>;
}

/** Whether explanation mode is on for this page (the market screens read their data with provenance). */
export function useExplaining(): boolean {
  const root = useContext(RootContext);
  return root.enabled && root.open !== null;
}

type ExplainableProps = {
  /** The figure's path in its carrier, as P0.2 declares it (`holds[2].hold`, `series[1].points[*].price`). */
  path: string;
  /** The raw value the API sent for that path, the value the screen formats. */
  shown: unknown;
  /** What the figure is, for the accessible name and the dialog heading ("Cardinal hold"). */
  label: string;
  /** The figure as the screen writes it ("4.5%"), for "Shown as". */
  text: string;
  children: ReactNode;
  className?: string;
  /** Tells apart a second display of the same figure on screen (`:note`), so every id on a page is unique. */
  idSuffix?: string;
};

const subscribeNothing = () => () => {};

/** False on the server and while hydrating, true after: the dialog is attached to `document.body`, which exists only then. */
function useInBrowser(): boolean {
  return useSyncExternalStore(subscribeNothing, () => true, () => false);
}

export function Explainable({ path, shown, label, text, children, className, idSuffix = "" }: ExplainableProps) {
  const root = useContext(RootContext);
  const scope = useContext(ScopeContext);
  const clear = useDisplayMode() === "clear";
  const inBrowser = useInBrowser();
  const figure = useRef<HTMLButtonElement>(null);
  // null until the reader opens or closes the dialog: then the `?explain=` id decides.
  const [choice, setOpened] = useState<boolean | null>(null);
  const id = scope ? explainId(scope.carrier, path) + idSuffix : null;
  const ready = Boolean(scope?.source);
  const named = root.enabled && id !== null && root.open === id;
  const opened = choice ?? (named && ready);
  const { presence } = root;
  useEffect(() => (named ? presence.add() : undefined), [named, presence]);

  if (!root.enabled || !scope || id === null) {
    return <span className={className}>{children}</span>;
  }
  // A figure is named by its label and the value it shows ("Cardinal hold: 4.5%"). F08: in Clear Mode, a figure that
  // shows no value of its own ("Explain this line") is named by its content instead: its label, hidden, then the
  // words on screen. Its name then holds what the reader sees (WCAG 2.5.3, label in name). Standard mode is unchanged.
  const byContent = !text && clear;
  const name = byContent ? undefined : `${label}: ${text}`;
  const content = byContent ? (
    <>
      <span className="sr-only">{`${label}: `}</span>
      {children}
    </>
  ) : (
    children
  );
  if (!ready) {
    return (
      <a href={explainHref(root.base, id)} data-explain-id={id} aria-label={name} title={EXPLAIN_HINT} className={className}>
        {content}
      </a>
    );
  }
  return (
    <>
      <button
        ref={figure}
        type="button"
        data-explain-id={id}
        aria-label={name}
        title={EXPLAIN_HINT}
        aria-haspopup="dialog"
        onClick={() => setOpened(true)}
        className={className ?? "cursor-help underline decoration-dotted decoration-line-strong underline-offset-4 hover:decoration-ink"}
      >
        {content}
      </button>
      {opened && scope.source && inBrowser ? (
        <ExplainDialog
          source={scope.source}
          path={path}
          shown={shown}
          label={label}
          text={text}
          returnFocus={figure}
          onClose={() => setOpened(false)}
        />
      ) : null}
    </>
  );
}

type PriceValue = { american: number; decimal: number; implied_probability: number };

/** A price in the user's format, explained as the whole price (the API's `PriceOut`). */
export function ExplainablePrice({ path, price, label, className }: { path: string; price: PriceValue; label: string; className?: string }) {
  const { format } = useOddsFormat();
  return (
    <Explainable path={path} shown={price} label={label} text={formatPrice(price, format)}>
      <Price price={price} className={className} />
    </Explainable>
  );
}

/** The note under a price (its implied probability, or "Best"): it explains the whole price it belongs to. */
export function ExplainablePriceNote({ path, price, best, label }: { path: string; price: PriceValue; best: boolean; label: string }) {
  const { format } = useOddsFormat();
  const note = priceNote(price, format, best);
  if (!note || best) return <PriceNote price={price} best={best} />;
  return (
    <Explainable path={path} shown={price} label={label} text={note} idSuffix=":note">
      <PriceNote price={price} best={best} />
    </Explainable>
  );
}

/** A number that is not a calculation (a count, an id, an echo of the request, a form field), with its reason. */
export function ExplainExempt({
  reason,
  item,
  children,
}: {
  reason: "count" | "identifier" | "echo" | "input" | "outside";
  /** For `outside` only: the backlog item that will put this figure under a record. */
  item?: string;
  children: ReactNode;
}) {
  return (
    <span data-explain-exempt={reason} data-explain-item={item}>
      {children}
    </span>
  );
}

/** Shown while explanation mode is on: the data time, Refresh and Done. */
export function ExplainBanner({ asOf, base }: { asOf: string | null; base: string }) {
  return (
    <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-panel border border-line bg-surface px-4 py-3 text-sm">
      {asOf ? (
        <p>
          Explanations are on. Figures as of <time dateTime={asOf}>{formatDateTime(asOf)}</time>; live updates are paused.
        </p>
      ) : (
        <p>{bannerText(null)}</p>
      )}
      <p className="flex gap-4">
        <a href={explainHref(base, "1")} className="inline-flex min-h-11 items-center underline underline-offset-4">
          Refresh
        </a>
        <a href={explainHref(base, null)} className="inline-flex min-h-11 items-center underline underline-offset-4">
          Done
        </a>
      </p>
      <ExplainMissing />
    </div>
  );
}

/**
 * Shown in explanation mode, inside the banner, when no figure on the page has the id in `?explain=`: the screen read
 * its data again with provenance and the figure is not in that answer. Known only once the page has mounted in the
 * browser, so the server and hydration render nothing; the banner is a status region, so the text is announced.
 */
export function ExplainMissing() {
  const root = useContext(RootContext);
  const { presence } = root;
  const missing = useSyncExternalStore(presence.subscribe, presence.missing, () => false);
  if (!root.enabled || root.open === null || root.open === "1" || !missing) return null;
  return <p className="basis-full">{FIGURE_GONE}</p>;
}

async function fetchExplanation(source: Source, path: string, shown: unknown): Promise<Explanation> {
  if (source.kind === "record") {
    return clientApi<Explanation>("/v1/explain", { body: { provenance: source.provenance, path, shown } });
  }
  if (source.kind === "calc") {
    const answer = await clientApi<{ provenance?: Provenance | null }>(`${source.endpoint}?provenance=true`, { body: source.body });
    if (!answer.provenance) throw new ClientApiError(422, "unverified_provenance", "This figure's record could not be checked.");
    return clientApi<Explanation>("/v1/explain", { body: { provenance: answer.provenance, path, shown } });
  }
  const body = source.kind === "bet" ? { source: "bet", bet_id: source.betId, path, shown } : { source: source.kind, path, shown };
  return clientApi<Explanation>("/v1/bets/explain", { body });
}

function Rows({ rows }: { rows: { label: string; value: string }[] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,10rem)_1fr] gap-x-3 gap-y-1">
      {rows.map((row, index) => (
        <div key={`${row.label}-${index}`} className="contents">
          <dt className="text-muted">{row.label}</dt>
          <dd className="num break-words">{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The explanation of one figure, in a native modal dialog: focus moves in and stays in, Escape and Close close it,
 * and focus returns to the figure (`returnFocus`, else whatever had focus when it opened).
 *
 * Rendered in the browser only, through a portal on `document.body`: most figures sit in a table cell or a number
 * set in the number font and aligned right, and a dialog inside that element would inherit its font and alignment.
 */
export function ExplainDialog({
  source,
  path,
  shown,
  label,
  text,
  returnFocus,
  onClose,
}: {
  source: Source;
  path: string;
  shown: unknown;
  label: string;
  text: string;
  returnFocus?: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<Element | null>(null);
  const [answer, setAnswer] = useState<Explanation | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The request is fixed when the dialog opens: a re-render of the screen does not ask again.
  const [request] = useState(() => ({ source, path, shown }));

  useEffect(() => {
    opener.current = document.activeElement;
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
    let live = true;
    fetchExplanation(request.source, request.path, request.shown).then(
      (found) => live && setAnswer(found),
      (reason: unknown) => {
        if (!live) return;
        setError(
          reason instanceof ClientApiError
            ? explainErrorMessage(reason.status, reason.code, reason.message)
            : "This explanation could not be loaded. Try again.",
        );
      },
    );
    return () => {
      live = false;
    };
  }, [request]);

  const close = useCallback(() => {
    dialog.current?.close();
    // A figure opened by `?explain=` opens with the page, when nothing has focus yet: return to the figure itself.
    const target = returnFocus?.current?.isConnected ? returnFocus.current : opener.current;
    if (target instanceof HTMLElement) target.focus();
    onClose();
  }, [onClose, returnFocus]);

  return createPortal(
    <dialog
      ref={dialog}
      aria-labelledby="explain-heading"
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      className="m-auto w-[min(40rem,calc(100vw-2rem))] rounded-panel border border-line bg-surface p-0 text-ink backdrop:bg-black/40"
    >
      <div className="max-h-[80vh] overflow-y-auto p-5 text-sm">
        <div className="flex items-start justify-between gap-3">
          <h2 id="explain-heading" className="text-base font-semibold">
            {label}
            {answer ? <span className="block text-sm font-normal text-muted">{answer.name}</span> : null}
          </h2>
          <button type="button" onClick={close} className="min-h-11 rounded-cell px-3 underline underline-offset-4">
            Close
          </button>
        </div>
        {error ? (
          <p role="alert" className="mt-4">
            {error}
          </p>
        ) : !answer ? (
          <p className="mt-4 text-muted" aria-live="polite">
            Loading the explanation…
          </p>
        ) : (
          <ExplanationBody answer={answer} text={text} />
        )}
      </div>
    </dialog>,
    document.body,
  );
}

export function ExplanationBody({ answer, text }: { answer: Explanation; text: string }) {
  return (
    <div className="mt-4 space-y-4">
      {answer.value_text !== null ? (
        <p>
          <span className="text-muted">Exact value </span>
          <span className="num">{answer.value_text}</span>
          {text && text !== answer.value_text ? <span className="block text-muted">Shown as {text}</span> : null}
        </p>
      ) : null}
      <div className="space-y-1">
        {answer.summary.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </div>
      {answer.formula ? (
        <p>
          <span className="text-muted">Formula </span>
          {answer.formula}
        </p>
      ) : null}
      {answer.steps.length ? (
        <section>
          <h3 className="font-medium">Earlier steps</h3>
          <ul className="mt-1 space-y-2">
            {answer.steps.map((step) => (
              <li key={`${step.method}-${step.output}`}>
                <p>
                  {step.name} <span className="text-muted">({step.method}, version {step.version})</span>
                </p>
                <p className="text-muted">{step.formula}</p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {answer.arguments.length ? <Rows rows={answer.arguments} /> : null}
      {answer.inputs.map((input) => (
        <section key={input.name}>
          <h3 className="font-medium">{input.label}</h3>
          <div className="mt-1">
            <Rows rows={input.rows} />
          </div>
          {input.more ? <p className="mt-1 text-muted">And {input.more} more.</p> : null}
          {input.name === "facts" ? <p className="mt-1 text-muted">The full list is your settled bets in the tracker.</p> : null}
        </section>
      ))}
      {answer.subjects.length ? (
        <Rows rows={answer.subjects.map((subject) => ({ label: subject.path, value: String(subject.value) }))} />
      ) : null}
      <Rows
        rows={[
          { label: "Data as of", value: answer.as_of },
          ...(answer.stored_at ? [{ label: "Stored", value: answer.stored_at }] : []),
          ...(answer.source_books.length
            ? [{ label: "Data from", value: answer.source_books.map((book) => book.name ?? book.key).join(", ") }]
            : []),
          ...(answer.method ? [{ label: "Method", value: `${answer.method}, version ${answer.version}` }] : []),
        ]}
      />
      <p className="flex flex-wrap gap-3">
        <a href="/methodology" className="underline underline-offset-4">
          How OddVex calculates
        </a>
        {answer.data_mode === "synthetic" ? <span className="rounded-cell bg-accent-soft px-2 text-xs">Synthetic data</span> : null}
      </p>
    </div>
  );
}

let catalog: Promise<Map<string, WhyRule>> | null = null;

function loadCatalog(): Promise<Map<string, WhyRule>> {
  catalog ??= clientApi<{ rules: WhyRule[] }>("/v1/explain/why").then(
    (found) => new Map(found.rules.map((rule) => [rule.key, rule])),
    () => {
      catalog = null;
      return new Map<string, WhyRule>();
    },
  );
  return catalog;
}

/** "Why is this here?": the reviewed rule that put a card or an alert on screen (`value.row`, `notification.<kind>`). */
export function WhyLink({ ruleKey }: { ruleKey: string }) {
  const root = useContext(RootContext);
  const [rule, setRule] = useState<WhyRule | null | undefined>(undefined);
  if (!root.enabled) return null;
  return (
    <details
      className="text-xs"
      onToggle={(event) => {
        if ((event.currentTarget as HTMLDetailsElement).open && rule === undefined) {
          loadCatalog().then((found) => setRule(found.get(ruleKey) ?? null));
        }
      }}
    >
      <summary className="inline-flex min-h-11 cursor-pointer items-center text-muted underline underline-offset-4">Why is this here?</summary>
      {rule === undefined ? (
        <p className="text-muted">Loading…</p>
      ) : rule === null ? null : (
        <div className="mt-1 space-y-1">
          <p className="font-medium">{rule.title}</p>
          {rule.summary.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
    </details>
  );
}

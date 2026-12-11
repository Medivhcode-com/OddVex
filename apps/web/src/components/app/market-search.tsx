"use client";

import Link from "next/link";
import { useActionState, useEffect, useId, useRef } from "react";
import { Button, Notice } from "@/components/ui/primitives";
import { SUPPORT_TITLE, supportParts } from "@/lib/assistant-support";
import { isMarketHref, MAX_QUERY_LENGTH, type SearchChoice, type SearchResult } from "@/lib/search";
import { searchMarkets, type SearchState } from "@/lib/search-actions";

const initial: SearchState = { seq: 0, q: "" };

/**
 * The market search form (F13). It posts to a server action, so the phrase travels in a POST
 * body and never in a URL, and the form works before the page's script has loaded. A choice
 * that opens a market is a link to that market's page; a choice that needs another step is a
 * submit button of the same form, so the phrase is posted again instead of being put in a link.
 */
export function MarketSearch() {
  const [state, action, pending] = useActionState(searchMarkets, initial);
  const inputId = useId();
  const resultRef = useRef<HTMLHeadingElement>(null);

  // After each answer, move focus to its heading so a screen reader reads the result first.
  useEffect(() => {
    if (state.seq > 0) resultRef.current?.focus();
  }, [state.seq]);

  return (
    <form role="search" action={action} className="space-y-5" aria-busy={pending}>
      <div>
        <label htmlFor={inputId} className="mb-1.5 block text-sm font-medium">
          Search markets
        </label>
        <div className="flex gap-2">
          <input
            key={state.seq}
            id={inputId}
            name="q"
            type="search"
            defaultValue={state.q}
            maxLength={MAX_QUERY_LENGTH}
            autoComplete="off"
            enterKeyHint="search"
            aria-describedby={`${inputId}-hint`}
            className="min-h-11 min-w-0 flex-1 rounded-cell border border-line-strong bg-bg px-3 text-[0.9375rem] text-ink placeholder:text-muted/70 focus:border-second"
          />
          <Button type="submit" disabled={pending}>
            {pending ? "Searching" : "Search"}
          </Button>
        </div>
        <p id={`${inputId}-hint`} className="mt-1 text-sm text-muted">
          A player&apos;s full or last name, or a team&apos;s name, city or abbreviation, and a market such as points, rebounds, spread or total.
        </p>
      </div>
      {/* The phrase the shown choices belong to. A choice is applied only while the phrase is unchanged. */}
      <input type="hidden" name="answered" value={state.result?.status === "choose" ? state.q : ""} />
      {state.seq > 0 ? (
        <section aria-labelledby={`${inputId}-result`} className="space-y-3">
          <h2 id={`${inputId}-result`} ref={resultRef} tabIndex={-1} className="text-base font-semibold outline-none">
            {heading(state)}
          </h2>
          {state.error ? <Notice tone="error">{state.error}</Notice> : null}
          {state.result ? <Answer result={state.result} /> : null}
        </section>
      ) : null}
    </form>
  );
}

function heading(state: SearchState): string {
  if (state.error) return "Search could not run";
  const result = state.result;
  if (!result) return "Result";
  if (result.status === "support" && (result.reason === "crisis" || result.reason === "distress" || result.reason === "underage")) return SUPPORT_TITLE[result.reason];
  if (result.status === "choose") return "Choose one";
  if (result.status === "resolved") return "Market found";
  if (result.status === "not_carried") return "Not carried";
  if (result.status === "no_match") return "No match";
  return "Not understood";
}

function Answer({ result }: { result: SearchResult }) {
  if (result.status === "support") {
    return (
      <div data-support-case={result.reason} className="space-y-3 rounded-panel border border-second/40 bg-second-soft px-4 py-3">
        {result.explanation.split(/\n{2,}/).map((paragraph, index) => (
          <SupportParagraph key={index} text={paragraph} />
        ))}
        <p className="text-sm">
          <Link href="/responsible-gambling" className="font-medium text-ink underline underline-offset-4">
            Responsible gambling
          </Link>
        </p>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <p className="leading-relaxed">{result.explanation}</p>
      {result.unrecognised.length ? (
        <div className="text-sm">
          <p className="font-medium">Not recognised</p>
          <ul className="mt-1 flex flex-wrap gap-2">
            {result.unrecognised.map((words) => (
              <li key={words} className="rounded-full border border-line-strong px-3 py-0.5">
                {words}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {result.status === "resolved" && result.target && isMarketHref(result.target.href) ? (
        <p>
          <Link href={result.target.href} className="font-medium text-ink underline underline-offset-4">
            Open {result.target.market_label}
          </Link>
        </p>
      ) : null}
      {result.choices.length ? (
        <ul className="divide-y divide-line rounded-panel border border-line">
          {result.choices.map((choice, index) => (
            <li key={index}>
              <ChoiceItem choice={choice} />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function ChoiceItem({ choice }: { choice: SearchChoice }) {
  const body = (
    <>
      <span className="block font-medium">{choice.label}</span>
      <span className="block text-sm text-muted">{choice.detail}</span>
    </>
  );
  const row = "block min-h-11 w-full px-3 py-2.5 text-left hover:bg-raised";
  if (choice.target && isMarketHref(choice.target.href)) {
    return (
      <Link href={choice.target.href} className={row}>
        {body}
      </Link>
    );
  }
  return (
    <button type="submit" name="refine" value={JSON.stringify(choice.refine)} className={row}>
      {body}
    </button>
  );
}

/** One paragraph of a support reply, with every helpline, crisis and emergency number as a link. */
function SupportParagraph({ text }: { text: string }) {
  return (
    <p className="leading-relaxed">
      {supportParts(text).map((part, index) =>
        part.href ? (
          <a key={index} href={part.href} className="whitespace-nowrap font-medium text-ink underline underline-offset-4">
            {part.text}
          </a>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </p>
  );
}

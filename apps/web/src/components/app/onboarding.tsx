"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Schemas } from "@oddvex/types";
import { useProfileSettings } from "@/components/app/odds-format";
import { Badge, Button, ButtonLink, Field, Notice, Panel, SelectField } from "@/components/ui/primitives";
import { clientApi, ClientApiError } from "@/lib/client-api";
import {
  booksHeldNote,
  confirmBody,
  COPY,
  initialReview,
  moreNote,
  toggle,
  teamsWatchedNote,
  unitSource,
  type ConfirmAnswer,
  type Proposal,
  type Review,
} from "@/lib/onboarding";
import { syncRunMessage } from "@/lib/tracker-messages";

type Provider = Schemas["SyncProviderOut"];
type Connection = Schemas["SyncConnectionOut"];
type Run = Schemas["SyncRunOut"];
type Profile = Schemas["ProfileSettingsOut"];
type Options = Schemas["ProfileSettingsOptionsOut"];
type Step = "start" | "import" | "review";

function errorText(caught: unknown, fallback: string): string {
  return caught instanceof ClientApiError ? caught.message : fallback;
}

/**
 * Import-First Setup (F14), three steps with one heading each: start (connect or paste), import, review. Before Save
 * the only requests are reads, the existing sync connect and import, and the proposal, which writes nothing. Save
 * sends exactly what is ticked or changed (`confirmBody`), or nothing at all, and then opens Today.
 */
export function Onboarding({
  providers,
  profile,
  options,
  next,
  saveText,
}: {
  providers: Provider[];
  profile: Profile;
  options: Options;
  next: string;
  /** "Save and go to Today" while the `today` flag is on, else "Save" (`saveLabel`). */
  saveText: string;
}) {
  const router = useRouter();
  const { adopt } = useProfileSettings();
  const [step, setStep] = useState<Step>("start");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [slip, setSlip] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  const provider = providers[0];

  // Focus follows the step, so a screen reader hears the new heading. Not on the first render.
  useEffect(() => {
    if (moved.current) heading.current?.focus();
    moved.current = true;
  }, [step]);

  async function propose(body: { source: "bets" } | { source: "slip"; text: string }) {
    const answer = await clientApi<Proposal>("/v1/me/onboarding/proposal", { body });
    setProposal(answer);
    setReview(initialReview(answer, profile));
    setStep("review");
  }

  async function connectAndImport() {
    if (!provider) return;
    setBusy(true);
    setError(null);
    setStep("import");
    setStatus("Connecting and importing.");
    try {
      let id = connectionId;
      if (id === null) {
        try {
          id = (await clientApi<Connection>("/v1/sync/connections", { body: { provider: provider.key } })).id;
        } catch (caught) {
          if (!(caught instanceof ClientApiError && caught.status === 409 && caught.code === "already_connected")) throw caught;
          const existing = (await clientApi<Connection[]>("/v1/sync/connections")).find((c) => c.provider === provider.key);
          if (!existing) throw caught;
          id = existing.id;
        }
        setConnectionId(id);
      }
      const run = await clientApi<Run>(`/v1/sync/connections/${id}/sync`, { method: "POST", body: {} });
      const message = syncRunMessage(run);
      if (run.status === "failed") {
        setStatus(null);
        setError(message.text);
        return;
      }
      setStatus(message.text);
      await propose({ source: "bets" });
    } catch (caught) {
      setStatus(null);
      setError(errorText(caught, "The import did not finish. Try again."));
    } finally {
      setBusy(false);
    }
  }

  async function readSlip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!slip.trim()) return setError("Paste the text of one bet slip.");
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await propose({ source: "slip", text: slip });
    } catch (caught) {
      setError(errorText(caught, "The slip could not be read. Try again."));
    } finally {
      setBusy(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!review) return;
    const out = confirmBody(review, profile);
    if ("error" in out) return setError(out.error);
    setError(null);
    if (out.body === null) {
      router.push("/app");
      return;
    }
    setBusy(true);
    setStatus(COPY.saving);
    try {
      const answer = await clientApi<ConfirmAnswer>("/v1/me/onboarding/confirm", { body: out.body });
      adopt(answer.profile);
      setStatus("Saved.");
      router.push("/app");
    } catch (caught) {
      setStatus(null);
      setError(errorText(caught, "Nothing was saved. Try again."));
      setBusy(false);
    }
  }

  const live = (
    <div aria-live="polite" className="space-y-2">
      {status ? <p className="text-sm text-muted">{status}</p> : null}
      {error ? <Notice tone="error">{error}</Notice> : null}
    </div>
  );
  const headingClass = "text-lg font-semibold tracking-tight focus:outline-none";

  if (step === "review" && proposal && review) {
    const bookNames = proposal.books.map((b) => b.key);
    const teamIds = proposal.teams.map((t) => t.team_id);
    const heldNote = booksHeldNote(proposal.books_already_held);
    const watchedNote = teamsWatchedNote(proposal.teams_already_watched);
    const moreTeams = moreNote(proposal.teams_more, "team", "teams");
    const moreBooks = moreNote(proposal.books_more, "sportsbook", "sportsbooks");
    return (
      <Panel className="max-w-2xl">
        <form onSubmit={save} className="space-y-6 p-4 sm:p-5" aria-labelledby="welcome-step">
          <div className="space-y-1">
            <h2 id="welcome-step" ref={heading} tabIndex={-1} className={headingClass}>
              {COPY.reviewTitle}
            </h2>
            <p className="text-sm text-muted">{COPY.reviewIntro}</p>
            {proposal.data_mode === "synthetic" ? <Badge tone="second">Synthetic data</Badge> : null}
          </div>

          <div>
            <SelectField
              id="welcome-state"
              label={COPY.stateLegend}
              value={review.state}
              aria-describedby="welcome-state-note"
              onChange={(event) => setReview({ ...review, state: event.target.value as Review["state"] })}
            >
              <option value={options.unknown_state}>Prefer not to say</option>
              {options.states.map((option) => (
                <option key={option.code} value={option.code}>
                  {option.name}
                </option>
              ))}
            </SelectField>
            <p id="welcome-state-note" className="mt-1 text-sm text-muted">
              {proposal.state.reason_text} {COPY.stateNote}
            </p>
          </div>

          <fieldset>
            <legend className="mb-1.5 text-sm font-medium">{COPY.booksLegend}</legend>
            {proposal.books.length === 0 ? <p className="text-sm text-muted">{COPY.noBooks}</p> : null}
            <ul className="grid gap-x-4 sm:grid-cols-2">
              {proposal.books.map((book) => (
                <li key={book.key}>
                  <label className="flex min-h-11 cursor-pointer items-center gap-3">
                    <input
                      type="checkbox"
                      checked={review.books.includes(book.key)}
                      onChange={(event) => setReview({ ...review, books: toggle(review.books, book.key, event.target.checked, bookNames) })}
                      className="size-5 accent-[var(--ov-accent)]"
                    />
                    <span>
                      {book.name} <span className="text-sm text-muted">({book.bets} {book.bets === 1 ? "bet" : "bets"})</span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            {[heldNote, moreBooks].filter(Boolean).map((note) => (
              <p key={note} className="mt-1 text-sm text-muted">
                {note}
              </p>
            ))}
            {proposal.unmatched_sportsbooks.length ? (
              <p className="mt-1 text-sm text-muted">
                Not listed by OddVex: {proposal.unmatched_sportsbooks.map((book) => `${book.name} (${book.bets} ${book.bets === 1 ? "bet" : "bets"})`).join(", ")}.
              </p>
            ) : null}
          </fieldset>

          <fieldset>
            <legend className="mb-1.5 text-sm font-medium">{COPY.teamsLegend}</legend>
            {proposal.teams.length === 0 ? <p className="text-sm text-muted">{COPY.noTeams}</p> : null}
            <ul className="grid gap-x-4 sm:grid-cols-2">
              {proposal.teams.map((team) => (
                <li key={team.team_id}>
                  <label className="flex min-h-11 cursor-pointer items-center gap-3">
                    <input
                      type="checkbox"
                      checked={review.teams.includes(team.team_id)}
                      onChange={(event) => setReview({ ...review, teams: toggle(review.teams, team.team_id, event.target.checked, teamIds) })}
                      className="size-5 accent-[var(--ov-accent)]"
                    />
                    <span>
                      {team.name} <span className="text-sm text-muted">({team.league.toUpperCase()})</span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            {[watchedNote, moreTeams].filter(Boolean).map((note) => (
              <p key={note} className="mt-1 text-sm text-muted">
                {note}
              </p>
            ))}
          </fieldset>

          <div className="space-y-1">
            <Field
              id="welcome-unit"
              label={COPY.unitLabel}
              inputMode="decimal"
              value={review.unit}
              hint={`${unitSource(proposal.unit_size, proposal.source)} ${proposal.unit_size.method} ${COPY.unitEmpty}`}
              onChange={(event) => setReview({ ...review, unit: event.target.value })}
            />
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={busy}>
              {busy ? COPY.saving : saveText}
            </Button>
            <ButtonLink href={next} variant="secondary">
              {COPY.skip}
            </ButtonLink>
          </div>
          {live}
        </form>
      </Panel>
    );
  }

  if (step === "import") {
    return (
      <Panel className="max-w-2xl">
        <div className="space-y-4 p-4 sm:p-5">
          <h2 ref={heading} tabIndex={-1} className={headingClass}>
            {COPY.importTitle}
          </h2>
          {live}
          {error ? (
            <div className="flex flex-wrap gap-3">
              <Button onClick={connectAndImport} disabled={busy}>
                Retry
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  setError(null);
                  setStep("start");
                }}
                disabled={busy}
              >
                Back
              </Button>
              <ButtonLink href={next} variant="secondary">
                {COPY.skip}
              </ButtonLink>
            </div>
          ) : null}
        </div>
      </Panel>
    );
  }

  return (
    <Panel className="max-w-2xl">
      <div className="space-y-6 p-4 sm:p-5">
        <h2 ref={heading} tabIndex={-1} className={headingClass}>
          Start from your bets
        </h2>
        {provider ? (
          <section aria-labelledby="welcome-connect" className="space-y-2">
            <h3 id="welcome-connect" className="font-medium">
              {COPY.connectTitle}
            </h3>
            <p className="text-sm text-muted">{provider.description}</p>
            <Button onClick={connectAndImport} disabled={busy}>
              {COPY.connectAction} ({provider.name})
            </Button>
          </section>
        ) : null}
        <section aria-labelledby="welcome-paste" className="space-y-2">
          <h3 id="welcome-paste" className="font-medium">
            {COPY.pasteTitle}
          </h3>
          <form onSubmit={readSlip} className="space-y-2">
            <label htmlFor="welcome-slip" className="block text-sm text-muted">
              {COPY.pasteHint}
            </label>
            <textarea
              id="welcome-slip"
              value={slip}
              maxLength={4000}
              rows={5}
              onChange={(event) => setSlip(event.target.value)}
              className="w-full rounded-cell border border-line-strong bg-bg px-3 py-2 text-[0.9375rem] text-ink focus:border-second"
            />
            <Button type="submit" variant="secondary" disabled={busy}>
              {busy ? "Reading" : COPY.pasteAction}
            </Button>
          </form>
        </section>
        <p>
          <Link href={next} className="text-sm underline">
            {COPY.skip}
          </Link>
        </p>
        {live}
      </div>
    </Panel>
  );
}

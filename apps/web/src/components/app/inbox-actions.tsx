"use client";

import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/primitives";
import { clientApi, ClientApiError } from "@/lib/client-api";
import { actionPath, outcomeMessage, revertPath, type InboxAction, type InboxResolution } from "@/lib/sync-inbox";

const Announce = createContext<(text: string) => void>(() => {});

/**
 * One polite live region for the whole inbox page. It sits outside the cards, so the outcome
 * is still announced after the card that was acted on leaves the list.
 */
export function InboxAnnouncer({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState("");
  return (
    <Announce.Provider value={setMessage}>
      <p role="status" aria-live="polite" className="sr-only" data-testid="inbox-status">
        {message}
      </p>
      {children}
    </Announce.Provider>
  );
}

function useAction() {
  const router = useRouter();
  const announce = useContext(Announce);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(path: string, outcome: "action" | "revert", done: () => void) {
    setBusy(true);
    setError(null);
    try {
      const saved = await clientApi<InboxResolution>(path, { method: "POST" });
      done();
      announce(outcomeMessage(outcome === "revert" ? "revert" : saved));
      router.refresh();
    } catch (caught) {
      setError(caught instanceof ClientApiError ? caught.message : "That didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

/**
 * The buttons of one exception. Each action asks for confirmation first: the POST is the
 * confirmation the API records, and only the user's OddVex record changes.
 */
export function InboxActions({
  exceptionId,
  actions,
  correctionText,
  dismissText,
  title,
}: {
  exceptionId: string;
  actions: InboxAction[];
  correctionText: string | null;
  dismissText: string;
  title: string;
}) {
  const [pending, setPending] = useState<InboxAction | null>(null);
  const { busy, error, run } = useAction();
  // Keyboard focus follows the buttons that replace each other: to Confirm when the confirmation opens, and
  // back to the button that opened it on Cancel, so it never falls back to the document.
  const confirmRef = useRef<HTMLButtonElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);
  const [returnFocus, setReturnFocus] = useState<InboxAction | null>(null);
  useEffect(() => {
    if (pending !== null) confirmRef.current?.focus();
    else if (returnFocus !== null) openerRef.current?.focus();
  }, [pending, returnFocus]);
  const open = (action: InboxAction) => {
    setReturnFocus(null);
    setPending(action);
  };
  const cancel = () => {
    setReturnFocus(pending);
    setPending(null);
  };

  return (
    <div className="space-y-2 border-t border-line px-4 py-3 sm:px-5">
      {pending === null ? (
        <div className="flex flex-wrap gap-2">
          {actions.includes("correct") && correctionText ? (
            <Button size="sm" ref={returnFocus === "correct" ? openerRef : undefined} onClick={() => open("correct")} aria-label={`Correct my record: ${title}`}>
              Correct my record
            </Button>
          ) : null}
          {actions.includes("dismiss") ? (
            <Button size="sm" variant="secondary" ref={returnFocus === "dismiss" ? openerRef : undefined} onClick={() => open("dismiss")}>
              {dismissText}
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm">{pending === "correct" ? correctionText : `${dismissText}? Your bets do not change. You can undo this.`}</span>
          <Button size="sm" ref={confirmRef} disabled={busy} onClick={() => run(actionPath(exceptionId, pending), "action", () => setPending(null))}>
            {busy ? "Saving" : "Confirm"}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={cancel}>
            Cancel
          </Button>
        </div>
      )}
      {error ? (
        <p role="alert" className="text-sm text-error">
          {error}
        </p>
      ) : null}
    </div>
  );
}

/** Undo one history entry. The API refuses when the bet has changed since, and says why. */
export function UndoButton({ resolutionId, label }: { resolutionId: string; label: string }) {
  const [confirming, setConfirming] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <div className="flex flex-col items-end gap-1">
      {confirming ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="text-sm text-muted">Undo this?</span>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(revertPath(resolutionId), "revert", () => setConfirming(false))}>
            {busy ? "Undoing" : "Undo"}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>
            Keep
          </Button>
        </div>
      ) : (
        <Button size="sm" variant="ghost" aria-label={`Undo: ${label}`} onClick={() => setConfirming(true)}>
          Undo
        </Button>
      )}
      {error ? (
        <p role="alert" className="text-sm text-error">
          {error}
        </p>
      ) : null}
    </div>
  );
}

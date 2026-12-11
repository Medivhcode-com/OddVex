"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import clsx from "clsx";
import { HelplineLink } from "@/components/ui/helpline";
import { Button, Notice } from "@/components/ui/primitives";
import { clientApi } from "@/lib/client-api";
import { formatDay } from "@/lib/format";
import {
  QUIET_BANNER,
  QUIET_BETS_ACTION,
  QUIET_END_ACTION,
  QUIET_END_HREF,
  QUIET_END_ONLY,
  QUIET_END_QUESTION,
  QUIET_HELP_ACTION,
  QUIET_KEEP_ACTION,
  QUIET_NOT_CHANGED,
  QUIET_NOT_LOADED,
  QUIET_OFF_STATUS,
  QUIET_PLAN_BANNER,
  QUIET_SETTINGS_TEXT,
  QUIET_TITLE,
  quietBannerKind,
  quietChanged,
  quietEnds,
  quietPanelKind,
  quietReadOrder,
  quietSince,
  type ProfileQuiet,
  type QuietLoad,
  type QuietMode,
} from "@/lib/quiet";

type QuietValue = {
  /** `quiet_mode` reads as on and someone is signed in. Otherwise nothing is read. */
  active: boolean;
  load: QuietLoad;
  /** Takes an answer read elsewhere (a page's server read) without refreshing. */
  adopt: (quiet: QuietMode) => void;
  /** Takes the answer of a change and renders the pages again on the server with it. */
  apply: (quiet: QuietMode) => void;
};
const QuietContext = createContext<QuietValue>({ active: false, load: { state: "off" }, adopt: () => {}, apply: () => {} });

export function useQuiet(): QuietValue {
  return useContext(QuietContext);
}

/**
 * Quiet Mode for the app shell (F11). It holds the layout's read, takes the read of a paused screen or of Settings, reads
 * again when the tab becomes visible, and takes each change's answer. When an answer differs from what it holds it calls
 * `router.refresh()`, so a break started or ended on another device renders the pages here again with the right state.
 * While `quiet_mode` reads as off, or nobody is signed in, it reads nothing.
 */
export function QuietProvider({ flagOn, load, children }: { flagOn: boolean; load: QuietLoad; children: ReactNode }) {
  const router = useRouter();
  const active = flagOn && load.state !== "off";
  const [held, setHeld] = useState<QuietLoad>(load);
  const heldRef = useRef(held);
  useEffect(() => {
    heldRef.current = held;
  }, [held]);

  // Every server render of the shell passes what it read; adjusted while rendering, as React recommends for a changed prop.
  const [seenProp, setSeenProp] = useState(load);
  if (load !== seenProp) {
    setSeenProp(load);
    setHeld(load);
  }

  // A read started before the latest change (or the latest answer taken from a page) is stale and dropped.
  const [order] = useState(quietReadOrder);
  const adopt = useCallback(
    (quiet: QuietMode) => {
      order.changed();
      setHeld({ state: "ready", quiet });
    },
    [order],
  );
  const apply = useCallback(
    (quiet: QuietMode) => {
      order.changed();
      setHeld({ state: "ready", quiet });
      router.refresh();
    },
    [order, router],
  );

  useEffect(() => {
    if (!active) return;
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      const current = order.started();
      clientApi<QuietMode>("/v1/me/quiet").then(
        (quiet) => {
          if (current() && quietChanged(heldRef.current, quiet)) apply(quiet);
        },
        () => {
          // The last answer read stays in use; the API withholds market content whatever it says.
        },
      );
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [active, apply, order]);

  return <QuietContext.Provider value={{ active, load: held, adopt, apply }}>{children}</QuietContext.Provider>;
}

/** Rendered by the paused screen and by Settings: hands the page's own server read to the shell's provider. */
export function QuietSeen({ load }: { load: QuietLoad }) {
  const { adopt } = useQuiet();
  const quiet = load.state === "ready" ? load.quiet : null;
  useEffect(() => {
    if (quiet) adopt(quiet);
  }, [quiet, adopt]);
  return null;
}

/** The actions on the banner and on the paused screen. End Quiet Mode opens the Settings confirm step; it never ends a break by itself. */
export function QuietActions({ end }: { end: boolean }) {
  const link = "inline-flex min-h-11 items-center text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink";
  return (
    <ul className="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
      {end ? (
        <li>
          <Link href={QUIET_END_HREF} className={link}>
            {QUIET_END_ACTION}
          </Link>
        </li>
      ) : null}
      <li>
        <Link href="/app/tracker" className={link}>
          {QUIET_BETS_ACTION}
        </Link>
      </li>
      <li className="inline-flex min-h-11 items-center gap-1.5 text-muted">
        <Link href="/responsible-gambling" className={link}>
          {QUIET_HELP_ACTION}
        </Link>
        <span aria-hidden="true">·</span>
        <HelplineLink className="text-ink underline" />
      </li>
    </ul>
  );
}

/** The notice above every screen that stays reachable during a break. Not on a hidden screen, which shows the paused screen. */
export function QuietBanner() {
  const { load } = useQuiet();
  const pathname = usePathname() ?? "";
  const kind = quietBannerKind(load, pathname);
  if (!kind || load.state !== "ready") return null;
  const ends = quietEnds(load.quiet.until, formatDay);
  return (
    <section aria-label={QUIET_TITLE} data-testid="quiet-banner" className="mb-6 rounded-panel border border-second/40 bg-second-soft px-4 py-3">
      <p className="text-sm font-medium">{kind === "own" ? QUIET_BANNER : ends ? `${QUIET_PLAN_BANNER} ${ends}` : QUIET_PLAN_BANNER}</p>
      <QuietActions end={kind === "own"} />
    </section>
  );
}

/** The inline confirm step: the only place a break is ended. Opens with focus on "Keep it on"; Escape cancels. */
function EndConfirm({ busy, onKeep, onEnd }: { busy: boolean; onKeep: () => void; onEnd: () => void }) {
  const keep = useRef<HTMLButtonElement>(null);
  const questionId = useId();
  useEffect(() => {
    keep.current?.focus();
  }, []);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onKeep();
    }
  };
  return (
    <div role="group" aria-labelledby={questionId} onKeyDown={onKeyDown} className="space-y-3 rounded-cell border border-line-strong p-3" data-testid="quiet-confirm">
      <p id={questionId} className="text-sm">
        {QUIET_END_QUESTION}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button ref={keep} type="button" onClick={onKeep} disabled={busy}>
          {QUIET_KEEP_ACTION}
        </Button>
        <Button type="button" variant="secondary" onClick={onEnd} disabled={busy}>
          {QUIET_END_ACTION}
        </Button>
      </div>
    </div>
  );
}

/**
 * The Quiet Mode panel in Settings. While `quiet_mode` reads as on: a real switch for the user's own break (turning it on
 * sends `{on: true}`; turning it off opens the confirm step). While it is off, but the profile says the user's own break is
 * running: only "Quiet Mode is on." and End Quiet Mode, so a break can always be ended. Otherwise nothing.
 */
export function QuietModePanel({
  flagOn,
  load,
  profileQuiet,
  confirmEnd = false,
}: {
  flagOn: boolean;
  load: QuietLoad;
  profileQuiet: ProfileQuiet | null;
  confirmEnd?: boolean;
}) {
  const router = useRouter();
  const { apply } = useQuiet();
  const labelId = useId();
  const statusId = useId();
  const switchRef = useRef<HTMLButtonElement>(null);
  const [current, setCurrent] = useState<QuietLoad>(load);
  const [seenLoad, setSeenLoad] = useState(load);
  if (load !== seenLoad) {
    setSeenLoad(load);
    setCurrent(load);
  }
  const kind = quietPanelKind(flagOn, current, profileQuiet);
  const own = current.state === "ready" ? current.quiet.own_break : kind === "end_only";
  const [confirming, setConfirming] = useState(confirmEnd && own);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ended, setEnded] = useState(false);

  // End Quiet Mode on the banner links here with `?quiet=end`. On Settings itself that navigation keeps this panel
  // mounted, so the step opens when the parameter appears, not only on the first render. The parameter is dropped again
  // when the step closes, so the next press opens it once more.
  const wantsEnd = useSearchParams()?.get("quiet") === "end";
  const [seenWantsEnd, setSeenWantsEnd] = useState(wantsEnd);
  if (wantsEnd !== seenWantsEnd) {
    setSeenWantsEnd(wantsEnd);
    if (wantsEnd && own) setConfirming(true);
  }
  const close = () => {
    setConfirming(false);
    const url = new URL(window.location.href);
    if (url.searchParams.get("quiet") === "end") {
      url.searchParams.delete("quiet");
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    }
  };

  async function send(on: boolean) {
    setBusy(true);
    setError(null);
    try {
      const answer = await clientApi<QuietMode>("/v1/me/quiet", { method: "PUT", body: { on } });
      close();
      if (kind === "end_only") {
        setEnded(true);
        router.refresh();
      } else {
        setCurrent({ state: "ready", quiet: answer });
        apply(answer);
      }
      switchRef.current?.focus();
    } catch {
      setError(QUIET_NOT_CHANGED);
    } finally {
      setBusy(false);
    }
  }

  const keep = () => {
    close();
    switchRef.current?.focus();
  };

  if (kind === "none" && !ended) return null;
  const text = <p className="text-sm leading-relaxed text-muted">{QUIET_SETTINGS_TEXT.join(" ")}</p>;

  if (kind === "end_only" || (kind === "none" && ended)) {
    return (
      <div className="space-y-3 p-4 sm:p-5" data-testid="quiet-end-only">
        <p role="status" aria-live="polite" className="font-medium">
          {ended ? "Quiet Mode is off." : QUIET_END_ONLY}
        </p>
        {!ended && !confirming ? (
          <Button ref={switchRef} type="button" variant="secondary" onClick={() => setConfirming(true)} disabled={busy}>
            {QUIET_END_ACTION}
          </Button>
        ) : null}
        {!ended && confirming ? <EndConfirm busy={busy} onKeep={keep} onEnd={() => void send(false)} /> : null}
        {error ? <Notice tone="error">{error}</Notice> : null}
      </div>
    );
  }

  const quiet = current.state === "ready" ? current.quiet : null;
  const status = kind === "error" ? QUIET_NOT_LOADED : own ? quietSince(quiet?.since ?? null, formatDay) : QUIET_OFF_STATUS;
  const planOnly = quiet !== null && quiet.plan_break;
  const ends = quiet ? quietEnds(quiet.until, formatDay) : "";
  return (
    <div className="space-y-4 p-4 sm:p-5" data-testid="quiet-panel">
      {text}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <span id={labelId}>{QUIET_TITLE}</span>
        <button
          ref={switchRef}
          type="button"
          role="switch"
          aria-checked={own}
          aria-labelledby={labelId}
          aria-describedby={statusId}
          disabled={busy || kind === "error"}
          onClick={() => (own ? setConfirming(true) : void send(true))}
          className={clsx(
            "inline-flex min-h-11 min-w-20 items-center justify-center gap-2 rounded-full border px-3 text-sm font-medium disabled:opacity-60",
            own ? "border-accent bg-accent text-accent-ink" : "border-line-strong bg-bg text-ink",
          )}
        >
          <span aria-hidden="true" className={clsx("size-3 rounded-full", own ? "bg-accent-ink" : "border border-line-strong")} />
          {own ? "On" : "Off"}
        </button>
      </div>
      <p id={statusId} role="status" aria-live="polite" className="text-sm text-muted">
        {status}
      </p>
      {planOnly ? <p className="text-sm">{ends ? `${QUIET_PLAN_BANNER} ${ends}` : QUIET_PLAN_BANNER}</p> : null}
      {confirming && own ? <EndConfirm busy={busy} onKeep={keep} onEnd={() => void send(false)} /> : null}
      {error ? <Notice tone="error">{error}</Notice> : null}
    </div>
  );
}

"use client";

import { createContext, useContext, useEffect, useLayoutEffect, useState, type FocusEvent, type HTMLAttributes, type ReactNode } from "react";
import { useDisplayMode, useOddsFormat } from "@/components/app/odds-format";
import { browserClock, RowAnnouncer, type Clock } from "@/lib/announcer";
import { rowSummary, type RowParts } from "@/lib/clear-mode";

/**
 * F08 Clear Mode in the app shell. The mode comes only from the server's profile document (`useDisplayMode`): the
 * server answers `clear` only while the `clear_mode` flag is on and the plan includes it. In standard mode every
 * component here renders exactly what the page rendered before F08: no attribute, no live region, no handler, no
 * `tabIndex`.
 */

/** The page's one `RowAnnouncer`, or null outside Clear Mode (and outside the shell). */
const AnnouncerContext = createContext<RowAnnouncer | null>(null);
/** The latest announcement; a new `n` is a new node in the live region, so an identical text is still spoken. */
const SpokenContext = createContext<{ n: number; text: string } | null>(null);

/** Owns the page's only `RowAnnouncer`, created once, wired to the browser's clock unless a test passes one. */
export function ClearAnnouncer({ clock, children }: { clock?: Clock; children: ReactNode }) {
  const clear = useDisplayMode() === "clear";
  const [spoken, setSpoken] = useState<{ n: number; text: string } | null>(null);
  const [announcer] = useState(() => new RowAnnouncer(clock ?? browserClock, (text) => setSpoken((prev) => ({ n: (prev?.n ?? 0) + 1, text }))));
  useEffect(() => {
    if (!clear) return;
    return () => {
      announcer.reset();
      setSpoken(null);
    };
  }, [clear, announcer]);
  return (
    <AnnouncerContext.Provider value={clear ? announcer : null}>
      <SpokenContext.Provider value={clear ? spoken : null}>{children}</SpokenContext.Provider>
    </AnnouncerContext.Provider>
  );
}

/** The one polite live region, written only from the announcer's `speak` callback, one node per announcement. */
export function ClearLiveRegion() {
  const announcer = useContext(AnnouncerContext);
  const spoken = useContext(SpokenContext);
  if (!announcer) return null;
  return (
    <div role="status" aria-live="polite" aria-atomic="true" data-clear-announcer="" className="sr-only">
      {spoken ? <span key={spoken.n}>{spoken.text}</span> : null}
    </div>
  );
}

/**
 * The app shell's frame (the grid that holds the sidebar and the content). In Clear Mode it carries
 * `data-display="clear"`, which the server render already puts there, so a Clear Mode user's first paint is clear; it
 * also puts the attribute on <html> so the skip link, the page background and any popover follow.
 */
export function ShellFrame({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <ClearAnnouncer>
      <Frame className={className}>{children}</Frame>
    </ClearAnnouncer>
  );
}

function Frame({ className, children }: { className?: string; children: ReactNode }) {
  const clear = useDisplayMode() === "clear";
  useLayoutEffect(() => {
    if (!clear) return;
    const root = document.documentElement;
    root.dataset.display = "clear";
    return () => {
      delete root.dataset.display;
    };
  }, [clear]);
  return (
    <div className={className} data-display={clear ? "clear" : undefined}>
      {children}
      <ClearLiveRegion />
    </div>
  );
}

type RowTag = "tr" | "li";

/**
 * A row whose price updates are spoken in Clear Mode, at most once every 10 seconds and only while it holds keyboard
 * focus (focus anywhere inside it counts). It reads the page's shared announcer and never creates one. `focusable`
 * makes the row itself a tab stop, only for a row with no link or button inside. `clearProps` are attributes added
 * only in Clear Mode (`data-stale`).
 */
export function AnnouncedRow({
  as,
  rowKey,
  parts,
  focusable = false,
  clearProps,
  children,
  ...rest
}: {
  as: RowTag;
  rowKey: string;
  parts: RowParts;
  focusable?: boolean;
  clearProps?: Record<`data-${string}`, string | undefined>;
  children: ReactNode;
} & HTMLAttributes<HTMLElement>) {
  const announcer = useContext(AnnouncerContext);
  const { format } = useOddsFormat();
  const summary = announcer ? rowSummary(parts, format) : null;

  useEffect(() => {
    if (announcer && summary !== null) announcer.update(rowKey, summary);
  }, [announcer, rowKey, summary]);
  useEffect(() => {
    if (!announcer) return;
    return () => announcer.forget(rowKey);
  }, [announcer, rowKey]);

  const Tag = as;
  if (!announcer) return <Tag {...rest}>{children}</Tag>;
  const onBlur = (event: FocusEvent<HTMLElement>) => {
    const next = event.relatedTarget;
    if (!(next instanceof Node) || !event.currentTarget.contains(next)) announcer.blur(rowKey);
  };
  return (
    <Tag {...rest} {...clearProps} data-announced-row="" tabIndex={focusable ? 0 : undefined} onFocus={() => announcer.focus(rowKey)} onBlur={onBlur}>
      {children}
    </Tag>
  );
}

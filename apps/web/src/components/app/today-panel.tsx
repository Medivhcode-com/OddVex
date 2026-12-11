"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { EventCard } from "@/components/app/event-bits";
import { Price } from "@/components/app/odds-format";
import { useAutoRefreshPreference } from "@/components/app/auto-refresh";
import { Panel, PanelHeader } from "@/components/ui/primitives";
import { clientApi } from "@/lib/client-api";
import { formatDateTime, formatMoney } from "@/lib/format";
import { scheduleRefresh, todayView, type Today, type TodayCard } from "@/lib/today";

/**
 * Today (F04): the cards the API built, in its order. Every number on a card comes from the
 * API (the bet as the tracker returns it, the game as the watchlist returns it); this
 * component formats and prints them, nothing more.
 *
 * Refreshing: when the tab comes back into view the panel fetches again. When the account's
 * plan includes live refresh (`refresh.live`) it also fetches every `interval_seconds` while
 * the tab is visible, with a pause button; it starts paused for people who prefer reduced
 * motion (WCAG 2.2.2). Updates are not announced.
 */
export function TodayPanel({ initial, path, leagueNames }: { initial: Today; path: string; leagueNames: Record<string, string> }) {
  const [data, setData] = useState(initial);
  const [on, toggle] = useAutoRefreshPreference();
  const refetch = useCallback(() => {
    clientApi<Today>(path)
      .then(setData)
      .catch(() => {});
  }, [path]);
  const { live, interval_seconds: seconds } = data.refresh;

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") refetch();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refetch]);

  useEffect(
    () =>
      scheduleRefresh(
        { live, interval_seconds: seconds },
        { isActive: () => on && document.visibilityState === "visible", tick: refetch },
      ),
    [live, seconds, on, refetch],
  );

  const view = todayView(data);
  return (
    <Panel aria-labelledby="today-heading">
      <PanelHeader
        id="today-heading"
        title="Today"
        description={`Updated ${formatDateTime(data.as_of)}`}
        action={
          live && seconds ? (
            <button
              type="button"
              aria-pressed={on}
              onClick={toggle}
              className="inline-flex min-h-9 items-center gap-2 rounded-full border border-line px-3 text-xs font-medium text-muted hover:border-line-strong hover:text-ink"
            >
              <span aria-hidden="true" className={on ? "size-1.5 rounded-full bg-accent" : "size-1.5 rounded-full border border-muted"} />
              {on ? `Refreshing every ${seconds}s` : "Auto-refresh off"}
            </button>
          ) : null
        }
      />
      {view.message ? <p className="px-4 pt-4 font-medium sm:px-5">{view.message}</p> : null}
      {view.cards.length ? (
        <ol className="grid gap-3 p-4 sm:p-5 md:grid-cols-2">
          {view.cards.map((card) => (
            <li key={card.id}>
              <CardView card={card} leagueNames={leagueNames} />
            </li>
          ))}
        </ol>
      ) : (
        <p className="px-4 pb-4 pt-1 text-sm text-muted sm:px-5">Open bets, followed games starting soon and alerts you set show up here.</p>
      )}
      {view.more.length ? (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-3 text-sm sm:px-5">
          {view.more.map((link) => (
            <li key={link.key}>
              <Link href={link.href} className="text-muted underline underline-offset-4 hover:text-ink">
                {link.text}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </Panel>
  );
}

function CardView({ card, leagueNames }: { card: TodayCard; leagueNames: Record<string, string> }) {
  const headingId = `today-card-${card.id.replace(/[^A-Za-z0-9_-]/g, "-")}`;
  const linked = card.kind !== "watchlist_game";
  return (
    <article aria-labelledby={headingId} className="h-full rounded-panel border border-line bg-surface p-4">
      <h3 id={headingId} className="font-semibold">
        {linked ? (
          <Link href={card.href} className="underline-offset-4 hover:underline">
            {card.title}
          </Link>
        ) : (
          card.title
        )}
      </h3>
      <p className="mt-1 text-sm text-muted">{card.body}</p>
      <CardDetail card={card} leagueNames={leagueNames} />
    </article>
  );
}

function CardDetail({ card, leagueNames }: { card: TodayCard; leagueNames: Record<string, string> }) {
  switch (card.kind) {
    case "settlement": {
      const { bet } = card;
      const first = bet.legs[0]?.selection ?? "";
      const others = bet.legs.length - 1;
      return (
        <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
          <dt className="text-muted">Bet</dt>
          <dd className="min-w-0 truncate">{others > 0 ? `${first} and ${others} more ${others === 1 ? "leg" : "legs"}` : first}</dd>
          <dt className="text-muted">Book</dt>
          <dd>{bet.sportsbook}</dd>
          <dt className="text-muted">Stake</dt>
          <dd className="num">
            {formatMoney(bet.stake)} at <Price price={bet.combined_price} />
          </dd>
          <dt className="text-muted">Placed</dt>
          <dd>{formatDateTime(bet.placed_at)}</dd>
        </dl>
      );
    }
    case "open_bets":
      return (
        <p className="mt-3 text-sm">
          <span className="num font-medium">{card.count}</span> open
          {card.checked < card.count ? <span className="text-muted">. OddVex checked your {card.checked} oldest open bets.</span> : null}
        </p>
      );
    case "watchlist_game":
      return (
        <div className="mt-3">
          <EventCard event={card.event} leagueName={leagueNames[card.event.league] ?? card.event.league.toUpperCase()} />
        </div>
      );
    case "alert_reached":
      return (
        <p className="mt-3 text-sm">
          {card.alert.label}. <span className="text-muted">Reached {formatDateTime(card.alert.triggered_at)}.</span>
        </p>
      );
    case "last_research":
      return null;
    case "stake_reminder":
      return null;
  }
}

/** Shown in place of the panel when the API could not be reached for it. */
export function TodayUnavailable() {
  const router = useRouter();
  return (
    <Panel aria-labelledby="today-heading">
      <PanelHeader id="today-heading" title="Today" />
      <div role="alert" className="flex flex-wrap items-center gap-3 p-4 sm:p-5">
        <p className="text-sm text-muted">OddVex can&rsquo;t reach its data service, so Today did not load.</p>
        <button
          type="button"
          onClick={() => router.refresh()}
          className="inline-flex min-h-9 items-center rounded-full border border-line px-3.5 text-sm font-medium hover:border-line-strong hover:bg-raised"
        >
          Try again
        </button>
      </div>
    </Panel>
  );
}

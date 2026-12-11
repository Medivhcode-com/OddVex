import type { Metadata } from "next";
import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { ShellFrame } from "@/components/app/clear-mode";
import { BottomNav, SideNav } from "@/components/app/nav";
import { OddsFormatProvider, OddsFormatToggle } from "@/components/app/odds-format";
import { ResponsibleGamblingLine } from "@/components/ui/helpline";
import { Logo, LogoMark } from "@/components/ui/logo";
import { Badge, Button, ButtonLink } from "@/components/ui/primitives";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { api } from "@/lib/api";
import { logoutAction } from "@/lib/auth-actions";
import { flagOn, getFlags } from "@/lib/flags";
import { PROFILE_FLAG } from "@/lib/profile";
import { getProfile } from "@/lib/profile-server";
import { QuietBanner, QuietProvider } from "@/components/app/quiet";
import { QUIET_FLAG } from "@/lib/quiet";
import { getQuietState } from "@/lib/quiet-server";
import { currentUserForRender, oddsCookie } from "@/lib/session";
import type { Meta } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { robots: { index: false } };

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  // Chrome must render even when the API is down, so the error boundary has somewhere to live.
  // Feature flags that can't be read count as off, so a flagged entry point never shows by accident.
  const [user, cookie, meta, flags] = await Promise.all([
    currentUserForRender().catch((error) => {
      unstable_rethrow(error); // a suspended account or a dead session token is redirected to have its cookie cleared
      return null;
    }),
    oddsCookie(),
    api<Meta>("/v1/meta").catch(() => null),
    getFlags(),
  ]);
  // Profile settings (P0.4): read only while the flag is on and someone is signed in; otherwise no call is made.
  const profileFlag = flagOn(flags, PROFILE_FLAG);
  // Quiet Mode (F11): the same rule; `quiet_mode` reads as off while `suppression_hook` is off.
  const quietFlag = flagOn(flags, QUIET_FLAG);
  const [unread, profile, quiet] = await Promise.all([
    user
      ? api<{ unread_count: number }>("/v1/notifications/unread-count", { auth: true })
          .then((out) => out.unread_count)
          .catch(() => 0)
      : 0,
    getProfile(profileFlag, user?.id ?? null),
    getQuietState(quietFlag, user?.id ?? null),
  ]);

  return (
    // Keyed by the account, so a document held for one account is never compared with the next one's.
    <OddsFormatProvider key={user?.id ?? "signed-out"} cookie={cookie} flagOn={profileFlag} load={profile}>
      {/* F08: carries data-display="clear" and the one live region in Clear Mode; otherwise the same div as before. */}
      <ShellFrame className="lg:grid lg:grid-cols-[15rem_1fr]">
        <aside className="sticky top-0 hidden h-dvh flex-col border-r border-line bg-surface px-3 py-5 lg:flex">
          <Link href="/app" aria-label="OddVex home" className="mb-6 px-3">
            <Logo />
          </Link>
          <SideNav admin={user?.role === "admin"} flags={flags} />
          {/* Shown from 1024px up. Below that the sidebar is hidden and the same line closes the content column. */}
          <ResponsibleGamblingLine more className="mt-auto px-3" data-testid="shell-help-sidebar" />
        </aside>

        <div className="min-w-0">
          <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-bg/90 px-4 backdrop-blur sm:px-6">
            <Link href="/app" aria-label="OddVex home" className="shrink-0 lg:hidden">
              <LogoMark size={28} />
            </Link>
            {meta?.data_mode === "synthetic" ? (
              <span className="hidden sm:inline">
                <Badge tone="second">Synthetic data</Badge>
              </span>
            ) : null}
            {meta?.data_mode === "replay" ? (
              <span className="hidden sm:inline">
                <Badge tone="warn">Replay of past games</Badge>
              </span>
            ) : null}
            <div className="ml-auto flex min-w-0 items-center gap-1 sm:gap-2">
              <OddsFormatToggle />
              <div className="hidden md:block">
                <ThemeToggle />
              </div>
              {user ? (
                <Link
                  href="/app/alerts"
                  className="relative inline-flex min-h-9 items-center gap-1.5 rounded-cell px-2.5 text-sm text-muted hover:bg-raised hover:text-ink"
                >
                  <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M10 3a4.5 4.5 0 0 0-4.5 4.5c0 4-1.5 5-1.5 5h12s-1.5-1-1.5-5A4.5 4.5 0 0 0 10 3zM8.5 15.5a1.6 1.6 0 0 0 3 0" />
                  </svg>
                  <span className="sr-only">Notifications</span>
                  {unread > 0 ? (
                    <span className="num rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 text-accent-ink">
                      {unread > 99 ? "99+" : unread}
                      <span className="sr-only"> unread</span>
                    </span>
                  ) : null}
                </Link>
              ) : null}
              {user ? (
                <form action={logoutAction} className="flex items-center gap-2">
                  <span className="hidden max-w-32 truncate text-sm text-muted md:inline">{user.display_name}</span>
                  <Button type="submit" variant="ghost" size="sm">
                    Log out
                  </Button>
                </form>
              ) : (
                <ButtonLink href="/login" variant="secondary" size="sm">
                  Log in
                </ButtonLink>
              )}
            </div>
          </header>

          {meta?.data_mode === "synthetic" ? (
            <p className="border-b border-line bg-second-soft px-4 py-1.5 text-xs text-muted sm:hidden">
              Synthetic data. Teams, players and books are fictional.
            </p>
          ) : null}
          {meta?.data_mode === "replay" ? (
            <div className="border-b border-line bg-warn-soft px-4 py-2 text-xs leading-relaxed text-muted sm:px-6" data-testid="replay-notice">
              <p className="max-w-prose">
                <span className="font-semibold text-ink">Replay of past games, not live.</span> Results and player
                statistics are real history moved forward in time. The sportsbooks are fictional and every price and
                prop line is simulated.
              </p>
              {meta.attribution ? (
                <details className="mt-1 max-w-prose">
                  <summary className="cursor-pointer underline underline-offset-2">Data credit</summary>
                  <p className="mt-1">{meta.attribution}</p>
                </details>
              ) : null}
            </div>
          ) : null}

          <QuietProvider key={user?.id ?? "signed-out"} flagOn={quietFlag && user !== null} load={quiet}>
            <main id="main" className="mx-auto max-w-6xl px-4 pt-6 sm:px-6 lg:pb-12">
              <QuietBanner />
              {children}
            </main>
          </QuietProvider>
          {/*
            The 21+ / no wagers / helpline line for widths where the sidebar is hidden. It is part of
            the shell, so every screen has it, signed in or not, including the error and loading
            screens. Its bottom padding keeps it clear of the fixed bottom bar.
          */}
          <footer className="mx-auto max-w-6xl px-4 pb-28 pt-8 sm:px-6 lg:hidden">
            <ResponsibleGamblingLine more className="border-t border-line pt-4" data-testid="shell-help-footer" />
          </footer>
        </div>
      </ShellFrame>
      <BottomNav admin={user?.role === "admin"} flags={flags} />
    </OddsFormatProvider>
  );
}

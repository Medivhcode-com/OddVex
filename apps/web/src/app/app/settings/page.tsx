import type { Metadata } from "next";
import Link from "next/link";
import { ChangePasswordForm, ExportDataButton } from "@/components/app/account-forms";
import { ResendVerification } from "@/components/app/auth-forms";
import { DeleteAccountForm } from "@/components/app/delete-account";
import { NotificationPreferences, StakeReminderForm } from "@/components/app/notification-settings";
import { api } from "@/lib/api";
import type { Schemas } from "@oddvex/types";
import { DollarViewSwitch } from "@/components/app/dollar-view-switch";
import { AdoptProfile, OddsFormatToggle } from "@/components/app/odds-format";
import { PageHeader } from "@/components/app/page-header";
import { IMPLIED_NOTE, PROFILE_SYNC_NOTE, ProfileSettingsForm } from "@/components/app/profile-settings";
import { HelplineLink } from "@/components/ui/helpline";
import { CLEAR_MODE_FEATURE } from "@/lib/clear-mode";
import { Badge, Button, ButtonLink, Panel, PanelHeader } from "@/components/ui/primitives";
import { titleCase } from "@/lib/format";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { logoutEverywhereAction } from "@/lib/auth-actions";
import { flagOn, getFlags } from "@/lib/flags";
import { mayUse } from "@/lib/may-use";
import { ONBOARDING_FEATURE, onboardingOn, WELCOME_PATH } from "@/lib/onboarding";
import { PROFILE_FLAG } from "@/lib/profile";
import { QuietModePanel } from "@/components/app/quiet";
import { QUIET_FLAG, QUIET_TITLE, quietPanelKind } from "@/lib/quiet";
import { quietState } from "@/lib/quiet-server";
import { getProfile, getProfileOptions } from "@/lib/profile-server";
import { currentUser } from "@/lib/session";
import { HELPLINE } from "@/lib/site";

export const metadata: Metadata = { title: "Settings" };

export default async function SettingsPage({ searchParams }: { searchParams: Promise<{ quiet?: string }> }) {
  const user = await currentUser();
  const [prefs, reminder, entitlements] = user
    ? await Promise.all([
        api<Schemas["NotificationPreferencesOut"]>("/v1/me/notification-preferences", { auth: true }).catch(() => null),
        api<Schemas["StakeReminderOut"]>("/v1/me/stake-reminder", { auth: true }).catch(() => null),
        api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null),
      ])
    : [null, null, null];
  const flags = await getFlags();
  const community = flagOn(flags, "community");
  // Profile settings (P0.4): the panel and the options read exist only while the flag is on and someone is signed in.
  const profileFlag = flagOn(flags, PROFILE_FLAG);
  const profileOn = profileFlag && user !== null;
  // The layout is not rendered again when an in-app link opens this page, so the page reads the profile itself: a
  // change made on another device shows each time Settings is opened. On a full load this is the layout's read
  // (`getProfile` is cached per render), so no second call is made.
  const [profileOptions, profileLoad] = await Promise.all([getProfileOptions(profileFlag, user?.id ?? null), getProfile(profileFlag, user?.id ?? null)]);
  const plan = entitlements?.plan ?? user?.plan ?? null;
  // F08: the Clear Mode switch shows only when the server offers the mode and the account may use it.
  const offerClear = (profileOptions?.display_modes.includes("clear") ?? false) && mayUse(entitlements, CLEAR_MODE_FEATURE);
  // Quiet Mode (F11): read on every render of this page (an in-app link included), shared with the layout on a full load.
  // While `quiet_mode` reads as off, the panel shows only an End Quiet Mode form when the profile says the user's own break
  // is running, and makes no call of its own.
  const quietFlag = flagOn(flags, QUIET_FLAG);
  const quietLoad = await quietState();
  const profileQuiet = profileLoad.state === "ready" ? profileLoad.profile.quiet : null;
  const showQuiet = user !== null && quietPanelKind(quietFlag, quietLoad, profileQuiet) !== "none";
  const confirmEnd = (await searchParams).quiet === "end";
  // F14: the way back into Import-First Setup, only with its flags on and the entitlement.
  const onboarding = profileOn && onboardingOn(flags) && mayUse(entitlements, ONBOARDING_FEATURE);
  return (
    <>
      <PageHeader title="Settings" />
      <div className="max-w-2xl space-y-5">
        <Panel>
          <PanelHeader title="Display" description={profileOn ? "The odds format is saved to your account. The theme is saved in this browser." : "Saved in this browser."} />
          <div className="space-y-4 p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <span>Odds format</span>
              <OddsFormatToggle />
            </div>
            {profileFlag ? <p className="text-sm text-muted">{IMPLIED_NOTE}</p> : null}
            {/* Dollar View (F06): only while the account's document holds the setting and the server allows it. */}
            {profileOn && mayUse(entitlements, "dollar_view") ? <DollarViewSwitch /> : null}
            <div className="flex items-center justify-between gap-4">
              <span>Theme</span>
              <ThemeToggle />
            </div>
          </div>
        </Panel>

        {profileOn ? (
          <Panel aria-labelledby="settings-profile">
            <PanelHeader id="settings-profile" title="Profile" description={PROFILE_SYNC_NOTE} />
            <AdoptProfile load={profileLoad} />
            <ProfileSettingsForm options={profileOptions} offerClear={offerClear} />
            {onboarding ? (
              <p className="border-t border-line px-4 py-3 text-sm sm:px-5">
                <Link href={`${WELCOME_PATH}?next=${encodeURIComponent("/app/settings")}`} className="underline">
                  Set up from your bets
                </Link>
              </p>
            ) : null}
          </Panel>
        ) : null}

        <Panel aria-labelledby="settings-account">
          <PanelHeader id="settings-account" title="Account" />
          <div className="p-4 sm:p-5">
            {user ? (
              <div className="space-y-4">
                <dl className="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
                  <dt className="text-muted">Name</dt>
                  <dd>{user.display_name}</dd>
                  <dt className="text-muted">Email</dt>
                  <dd className="min-w-0">
                    <span className="break-all">{user.email}</span>
                    <span className="mt-1 block">
                      {user.email_verified ? <Badge tone="accent">Email verified</Badge> : <Badge tone="warn">Email not verified</Badge>}
                    </span>
                  </dd>
                  <dt className="text-muted">Plan</dt>
                  <dd>
                    <span>{plan ? titleCase(plan) : "Not available right now"}</span>
                    {entitlements?.preview ? <span className="mt-1 block text-muted">Preview: every feature is included</span> : null}
                  </dd>
                </dl>
                {user.email_verified ? null : (
                  <div className="space-y-2 border-t border-line pt-4">
                    <p className="text-sm text-muted">Confirming shows the address is yours. Nothing in OddVex is locked until you do.</p>
                    <ResendVerification />
                  </div>
                )}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-muted">You are not logged in.</p>
                <ButtonLink href="/login?next=/app/settings" variant="secondary" size="sm">
                  Log in
                </ButtonLink>
              </div>
            )}
          </div>
        </Panel>

        {showQuiet ? (
          <Panel aria-labelledby="settings-quiet" id="quiet-mode">
            <PanelHeader id="settings-quiet" title={QUIET_TITLE} />
            <QuietModePanel flagOn={quietFlag} load={quietLoad} profileQuiet={profileQuiet} confirmEnd={confirmEnd} />
          </Panel>
        ) : null}

        {prefs ? (
          <Panel aria-labelledby="settings-notifications">
            <PanelHeader id="settings-notifications" title="Notifications" description="Choose what OddVex tells you about." />
            <NotificationPreferences initial={prefs.in_app} community={community} />
          </Panel>
        ) : null}

        {reminder ? (
          <Panel aria-labelledby="settings-stake">
            <PanelHeader id="settings-stake" title="Weekly staking reminder" />
            <StakeReminderForm reminder={reminder} />
          </Panel>
        ) : null}

        <Panel>
          <PanelHeader title="Play within your limits" />
          <p className="p-4 text-sm leading-relaxed text-muted sm:p-5">
            If betting stops being fun, the {HELPLINE.name} is confidential and answers 24 hours a day, every day. Call{" "}
            <HelplineLink className="text-ink underline" /> or text{" "}
            <a href={HELPLINE.sms} className="text-ink underline">{HELPLINE.textTo}</a> ({HELPLINE.textDigits}), or read our{" "}
            <Link href="/responsible-gambling" className="text-ink underline">responsible gambling page</Link>.
          </p>
        </Panel>

        {user ? (
          <>
            <Panel>
              <PanelHeader title="Password" description="Changing it signs out every other device." />
              <div className="p-4 sm:p-5">
                <ChangePasswordForm />
              </div>
            </Panel>
            <Panel aria-labelledby="settings-sessions">
              <PanelHeader id="settings-sessions" title="Sessions" description="Ends every session of this account, on this device and any other. You then log in again." />
              <form action={logoutEverywhereAction} className="space-y-3 p-4 sm:p-5">
                <Button type="submit" variant="secondary">
                  Log out of all devices
                </Button>
                <p className="text-sm text-muted">OddVex does not keep separate sessions per device yet, so the Log out button at the top of the page does the same.</p>
              </form>
            </Panel>
            <Panel>
              <PanelHeader title="Your data" description="A JSON file with your account details, bets, watchlist, alerts, notifications, staking reminder, sync history, community data and your own security log entries. It never contains your password." />
              <div className="p-4 sm:p-5">
                <ExportDataButton />
              </div>
            </Panel>
          </>
        ) : null}

        {user ? (
          <Panel>
            <PanelHeader
              title="Delete account"
              description={`Removes your account, every bet you logged${community ? ", any sync connections and everything you posted in the community, graded picks included" : " and any sync connections"}. This can't be undone.`}
            />
            <div className="p-4 sm:p-5">
              <DeleteAccountForm />
            </div>
          </Panel>
        ) : null}
      </div>
    </>
  );
}

import type { Metadata } from "next";
import { redirect } from "next/navigation";
import type { Schemas } from "@oddvex/types";
import { Onboarding } from "@/components/app/onboarding";
import { PageHeader } from "@/components/app/page-header";
import { Notice } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { requireFlag } from "@/lib/flags";
import { mayUse } from "@/lib/may-use";
import { COPY, ONBOARDING_FEATURE, ONBOARDING_FLAGS, saveLabel, WELCOME_PATH } from "@/lib/onboarding";
import { getProfile, getProfileOptions } from "@/lib/profile-server";
import { safeNext, withNext } from "@/lib/safe-next";
import { currentUser } from "@/lib/session";

export const metadata: Metadata = { title: "Set up from your bets" };

/**
 * Import-First Setup (F14). Not found while `onboarding` or `profile_settings` is off; sent on to `next` when the
 * account may not use it. Every write happens only when the user presses Save (`POST /v1/me/onboarding/confirm`).
 */
export default async function WelcomePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const flags = await requireFlag(...ONBOARDING_FLAGS);
  const params = await searchParams;
  const next = safeNext(params.next);
  const user = await currentUser();
  if (!user) redirect(withNext("/login", withNext(WELCOME_PATH, next) ?? WELCOME_PATH) ?? "/login");
  const entitlements = await api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null);
  if (!mayUse(entitlements, ONBOARDING_FEATURE)) redirect(next);
  const [providers, load, options] = await Promise.all([
    api<Schemas["SyncProviderOut"][]>("/v1/sync/providers", { auth: true }).catch(() => [] as Schemas["SyncProviderOut"][]),
    getProfile(true, user.id),
    getProfileOptions(true, user.id),
  ]);
  return (
    <>
      <PageHeader title={COPY.title} description={COPY.intro} />
      {load.state === "ready" && options ? (
        <Onboarding providers={providers} profile={load.profile} options={options} next={next} saveText={saveLabel(flags)} />
      ) : (
        <div className="max-w-2xl">
          <Notice tone="error" title="Your settings could not be read">
            Nothing was changed. Reload the page to try again, or <a href={next}>skip for now</a>.
          </Notice>
        </div>
      )}
    </>
  );
}

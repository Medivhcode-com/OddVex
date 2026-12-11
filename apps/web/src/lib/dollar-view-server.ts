import "server-only";
import { cache } from "react";
import { headers } from "next/headers";
import { flagOn, getFlags } from "@/lib/flags";
import { DOLLAR_FLAG, dollarViewOf } from "@/lib/dollar-view";
import { PROFILE_FLAG } from "@/lib/profile";
import { getProfile } from "@/lib/profile-server";
import { currentUser } from "@/lib/session";

/** The header Next.js puts on a request from the app router (`next/dist/client/components/app-router-headers`). */
const RSC_HEADER = "rsc";

/** How long this server process trusts what it last read of the `dollar_view` and `profile_settings` flags. */
export const FLAG_MEMORY_MS = 30_000;

let remembered: { on: boolean; until: number } | null = null;

/** Forget the flags read (tests). */
export function forgetDollarFlag(): void {
  remembered = null;
}

/**
 * Whether both flags Dollar View needs are on. A full page load reads them with the layout (`getFlags`, cached per
 * render, so no further call). A soft navigation renders the page without the layout, so there this process's memory
 * of its last read answers for `FLAG_MEMORY_MS`, for every visitor; only when it is older does the page read
 * `GET /v1/flags` (public) itself. A read that failed (no flags at all; the API lists every known flag) is not
 * remembered. So with the flag off a full render adds no call, and a soft navigation at most one `GET /v1/flags` per
 * 30 seconds per server process. A flag switched on or off shows on the next full page load, and on soft navigations
 * within 30 seconds (the API ignores the parameter while the flag is off).
 */
async function flagsAllow(): Promise<boolean> {
  const now = Date.now();
  // A full page load renders the layout, which reads the flags anyway: read them with it (free, and fresh). A request
  // from the router (a soft navigation, `router.refresh()`) carries the `RSC` header and may use the memory.
  const fromRouter = (await headers()).get(RSC_HEADER) !== null;
  if (fromRouter && remembered && now < remembered.until) return remembered.on;
  const flags = await getFlags();
  const on = flagOn(flags, DOLLAR_FLAG) && flagOn(flags, PROFILE_FLAG);
  if (Object.keys(flags).length > 0) remembered = { on, until: now + FLAG_MEMORY_MS };
  return on;
}

/**
 * Whether this render's account wants Dollar View (F06). The flags come first: while `dollar_view` or
 * `profile_settings` is off, nothing about the user is read and nothing is added. Only with both on are the user and
 * the profile read, through `currentUser` and `getProfile`, each cached per render with the layout's arguments, so a
 * full render adds no call and a soft navigation adds the one profile read. `api()` asks only for one of the 18 Dollar
 * View requests, never for `/v1/flags`, `/v1/me` or `/v1/me/profile`, so this cannot call itself.
 */
export const dollarViewOn = cache(async (): Promise<boolean> => {
  if (!(await flagsAllow())) return false;
  const user = await currentUser().catch(() => null);
  if (!user) return false;
  const load = await getProfile(true, user.id);
  return load.state === "ready" && dollarViewOf(load.profile);
});

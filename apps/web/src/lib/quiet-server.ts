import "server-only";
import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { cache } from "react";
import { api, ApiError } from "@/lib/api";
import { flagOn, getFlags } from "@/lib/flags";
import { QUIET_FLAG, quietOn, type QuietLoad, type QuietMode } from "@/lib/quiet";
import { currentUserForRender } from "@/lib/session";

/**
 * The signed-in user's Quiet Mode, read once per render (the layout, a hidden page's guard, Settings and the assistant
 * share it). Nothing is read while the `quiet_mode` flag reads as off or nobody is signed in, so with the flag off the app
 * makes exactly the calls it made before F11.
 */
export const getQuietState = cache(async (flagIsOn: boolean, userId: string | null): Promise<QuietLoad> => {
  if (!flagIsOn || !userId) return { state: "off" };
  try {
    return { state: "ready", quiet: await api<QuietMode>("/v1/me/quiet", { auth: true }) };
  } catch (error) {
    // The flag was switched off, or the session ended, between the flags read and this one.
    if (error instanceof ApiError && (error.status === 401 || error.status === 404)) return { state: "off" };
    return { state: "error" };
  }
});

/**
 * Whether this render is for a viewer in Quiet Mode. A hidden page calls it as its first statement and returns the paused
 * screen when it is true, before it fetches anything, so nothing of the page reaches the HTML or the flight data. The flags
 * and the user come from the same per-render reads the layout makes: shared with it on a full load; on a client-side
 * navigation only the page renders, so they are read again there. With the flag off nothing more than the flags is asked.
 */
export const quietPaused = cache(async (): Promise<boolean> => quietOn(await quietState()));

/** This render's Quiet Mode read, under the same rules (`off` while the flag reads as off or nobody is signed in). */
export const quietState = cache(async (): Promise<QuietLoad> => {
  const flags = await getFlags();
  if (!flagOn(flags, QUIET_FLAG)) return { state: "off" };
  const user = await currentUserForRender().catch((error) => {
    unstable_rethrow(error); // a suspended account or a dead session token is redirected, as in the layout
    return null;
  });
  return getQuietState(true, user?.id ?? null);
});

/** The metadata of a hidden page while paused: no event or player name, and nothing fetched to find one. */
export const QUIET_METADATA: Metadata = { title: "Paused" };

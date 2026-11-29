import "server-only";
import { cache } from "react";
import { api, ApiError } from "@/lib/api";
import { normaliseProfile, type Profile, type ProfileLoad, type ProfileOptions } from "@/lib/profile";

/**
 * The signed-in user's profile settings, read once per render (the layout and the Settings page share it). Nothing is
 * read while the `profile_settings` flag is off or nobody is signed in, so with the flag off the app makes exactly
 * the calls it made before P0.4.
 */
export const getProfile = cache(async (flagIsOn: boolean, userId: string | null): Promise<ProfileLoad> => {
  if (!flagIsOn || !userId) return { state: "off" };
  try {
    return { state: "ready", profile: normaliseProfile(await api<Profile>("/v1/me/profile", { auth: true })) };
  } catch (error) {
    // The flag was switched off, or the session ended, between the flags read and this one.
    if (error instanceof ApiError && (error.status === 401 || (error.status === 404 && error.code === "feature_disabled"))) return { state: "off" };
    return { state: "error" };
  }
});

/** What the profile form offers (states, the data provider's sportsbooks, the limits), or null under the same rules. */
export const getProfileOptions = cache(async (flagIsOn: boolean, userId: string | null): Promise<ProfileOptions | null> => {
  if (!flagIsOn || !userId) return null;
  return api<ProfileOptions>("/v1/me/profile/options", { auth: true }).catch(() => null);
});

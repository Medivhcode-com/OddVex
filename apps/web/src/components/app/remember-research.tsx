"use client";

import { useEffect } from "react";
import { RESEARCH_COOKIE, RESEARCH_MAX_AGE_SECONDS, researchCookieValue } from "@/lib/today";

/**
 * Remembers on this browser the game or player the signed-in user opened, for Today's "Pick up
 * where you left off" card (F04). Rendered only while the `today` flag is on and someone is
 * signed in. The value names the account (`lib/today.ts`), so another account signing in on
 * this browser never gets the card. Nothing is sent anywhere until Today asks for it.
 */
export function RememberResearch({ userId, research }: { userId: string; research: string }) {
  useEffect(() => {
    const value = researchCookieValue(userId, research);
    if (!value) return;
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${RESEARCH_COOKIE}=${value}; Path=/app; Max-Age=${RESEARCH_MAX_AGE_SECONDS}; SameSite=Lax${secure}`;
  }, [userId, research]);
  return null;
}

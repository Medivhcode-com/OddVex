"use client";

import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import clsx from "clsx";
import { clientApi, ClientApiError } from "@/lib/client-api";
import { dollarViewOf, setBrowserDollarView } from "@/lib/dollar-view";
import { formatPrice, priceNote, type OddsFormat } from "@/lib/format";
import { accountOddsFormat, activeOddsFormat, cookieFormat, displayModeOf, newerProfile, normaliseProfile, type DisplayMode, type Profile, type ProfileLoad, type ProfileUpdate } from "@/lib/profile";

const COOKIE = "ov_odds";
export const PROFILE_NOT_LOADED = "Profile settings could not be loaded. Try again.";
export const PROFILE_NOT_SAVED = "That setting was not saved. Try again.";

type OddsFormatValue = { format: OddsFormat; setFormat: (f: OddsFormat) => void; available: boolean; offerImplied: boolean };
const OddsFormatContext = createContext<OddsFormatValue>({
  format: "american",
  setFormat: () => {},
  available: true,
  offerImplied: false,
});

export type ProfileValue = {
  /** The `profile_settings` flag is on and someone is signed in. Otherwise nothing is read or sent. */
  active: boolean;
  /** What the page shows: the server's document with the changes still on their way laid over it. */
  profile: Profile | null;
  /**
   * Sends only the fields given. Resolves true when the server took them. `refused` replaces the server's message
   * when it refuses the change (422 or 403), for a control whose refusal has a plain meaning (F08's Clear Mode switch).
   */
  update: (change: ProfileUpdate, refused?: string) => Promise<boolean>;
  /** Takes a document a page read on the server, by the same rule as every other read (`newerProfile`). */
  adopt: (doc: Profile) => void;
  saveError: string | null;
};
const ProfileContext = createContext<ProfileValue>({ active: false, profile: null, update: async () => false, adopt: () => {}, saveError: null });

function writeCookie(format: OddsFormat) {
  document.cookie = `${COOKIE}=${format}; path=/; max-age=31536000; samesite=lax`;
}

type Pending = Partial<Record<keyof ProfileUpdate, { value: unknown; token: number }>>;

/**
 * The odds format, and the account's profile settings (P0.4) while the `profile_settings` flag is on.
 *
 * The server is the source of truth: this holds the last document the server answered and never edits it locally. It
 * takes the document of every server render of the app shell (a full page load or `router.refresh()`; a shared layout
 * is not rendered again on an in-app navigation), the document the Settings page reads each time it is rendered on
 * the server (`AdoptProfile`), reads it again when the tab becomes visible, and takes every write's answer, all
 * through `newerProfile`. A change made on another device therefore shows on the next of those reads; following an
 * in-app link to any other page reads nothing, and there is no push.
 *
 * While the flag is off, or nobody is signed in, the format lives in the `ov_odds` cookie as before.
 */
export function OddsFormatProvider({
  cookie,
  flagOn = false,
  load = { state: "off" },
  children,
}: {
  cookie: string | undefined;
  flagOn?: boolean;
  load?: ProfileLoad;
  children: ReactNode;
}) {
  const active = flagOn && load.state !== "off";
  const [device, setDevice] = useState<OddsFormat>(() => cookieFormat(cookie, flagOn));
  const [held, setHeld] = useState<Profile | null>(load.state === "ready" ? load.profile : null);
  const [pending, setPending] = useState<Pending>({});
  const [saveError, setSaveError] = useState<string | null>(null);
  const seq = useRef(0);

  const adopt = useCallback((doc: Profile) => setHeld((prev) => newerProfile(prev, normaliseProfile(doc))), []);

  // Every server render of the shell passes the document it read (a full page load or `router.refresh()`; an in-app
  // navigation does not render the layout again); it goes through the same rule as any other read. Adjusted while
  // rendering, as React recommends for a changed prop.
  const propDoc = load.state === "ready" ? load.profile : null;
  const [seenProp, setSeenProp] = useState(propDoc);
  if (propDoc !== seenProp) {
    setSeenProp(propDoc);
    if (propDoc) setHeld((prev) => newerProfile(prev, normaliseProfile(propDoc)));
  }

  // Coming back to the tab reads the profile again.
  useEffect(() => {
    if (!active) return;
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      clientApi<Profile>("/v1/me/profile").then(adopt, () => {
        // The last document read stays in use.
      });
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [active, adopt]);

  // Once the account holds a choice, the cookie follows it, so a signed-out page in this browser opens on it too.
  // Saving another setting creates the account's row without a format, and leaves the cookie alone.
  const accountFormat = active ? accountOddsFormat(held) : null;
  useEffect(() => {
    if (accountFormat) writeCookie(accountFormat);
  }, [accountFormat]);

  const update = useCallback(
    async (change: ProfileUpdate, refused?: string) => {
      const token = ++seq.current;
      const keys = Object.keys(change) as (keyof ProfileUpdate)[];
      setSaveError(null);
      setPending((prev) => {
        const next = { ...prev };
        for (const key of keys) next[key] = { value: change[key], token };
        return next;
      });
      const settle = () =>
        setPending((prev) => {
          const next = { ...prev };
          for (const key of keys) if (next[key]?.token === token) delete next[key];
          return next;
        });
      try {
        adopt(await clientApi<Profile>("/v1/me/profile", { method: "PATCH", body: change }));
        settle();
        return true;
      } catch (caught) {
        settle();
        const status = caught instanceof ClientApiError ? caught.status : 0;
        if (refused !== undefined && (status === 422 || status === 403)) setSaveError(refused);
        else setSaveError(caught instanceof ClientApiError && caught.status === 422 ? caught.message : PROFILE_NOT_SAVED);
        return false;
      }
    },
    [adopt],
  );

  const shown = useMemo(() => {
    if (!held) return null;
    const overrides: Record<string, unknown> = {};
    for (const [key, entry] of Object.entries(pending)) overrides[key] = entry?.value;
    return { ...held, ...overrides } as Profile;
  }, [held, pending]);

  const odds = useMemo<OddsFormatValue>(() => {
    const now = activeOddsFormat({
      flagOn,
      load: !active ? { state: "off" } : shown ? { state: "ready", profile: shown } : { state: "error" },
      cookie: device,
    });
    const setFormat = (next: OddsFormat) => {
      // While the account holds no choice the browser's format is what shows, so it changes too.
      if (!active || accountOddsFormat(held) === null) {
        writeCookie(next);
        setDevice(next);
      }
      if (active && held) void update({ odds_format: next });
    };
    return { format: now.format, available: now.available, setFormat, offerImplied: flagOn };
  }, [flagOn, active, shown, held, device, update]);

  // Dollar View (F06): browser calls follow the document held (not a change still on its way).
  // Set after render, in the browser only, so a server render never writes this module's state.
  const dollarView = active && dollarViewOf(held);
  useEffect(() => {
    setBrowserDollarView(dollarView);
  }, [dollarView]);

  const profile = useMemo<ProfileValue>(
    () => ({ active, profile: active ? shown : null, update, adopt: active ? adopt : () => {}, saveError }),
    [active, shown, update, adopt, saveError],
  );

  return (
    <ProfileContext.Provider value={profile}>
      <OddsFormatContext.Provider value={odds}>{children}</OddsFormatContext.Provider>
    </ProfileContext.Provider>
  );
}

export function useOddsFormat() {
  return useContext(OddsFormatContext);
}

export function useProfileSettings() {
  return useContext(ProfileContext);
}

/**
 * F08: `clear` only when the profile document the page shows says so (the server answers `clear` only while Clear
 * Mode is available); `standard` otherwise, outside the provider and while the profile flag is off included.
 */
export function useDisplayMode(): DisplayMode {
  return displayModeOf(useContext(ProfileContext).profile);
}

/**
 * Hands a document a page read on the server to the provider. The Settings page renders it, so opening Settings, by an
 * in-app link too, reads the profile: the app shell's layout is not rendered again on an in-app navigation.
 */
export function AdoptProfile({ load }: { load: ProfileLoad }) {
  const { adopt } = useProfileSettings();
  const doc = load.state === "ready" ? load.profile : null;
  useEffect(() => {
    if (doc) adopt(doc);
  }, [doc, adopt]);
  return null;
}

/** Renders a price in the user's chosen format. Every field comes from the API's price; nothing is converted. */
export function Price({ price, className }: { price: { american: number; decimal: number; implied_probability: number }; className?: string }) {
  const { format } = useOddsFormat();
  return <span className={clsx("num", className)}>{formatPrice(price, format)}</span>;
}

/**
 * The line under a price in an odds table: "Best", or the implied probability unless the price already shows it. In
 * F08's Clear Mode the best price is spelled out as "Best price" with a check icon.
 */
export function PriceNote({ price, best }: { price: { implied_probability: number }; best: boolean }) {
  const { format } = useOddsFormat();
  const text = priceNote(price, format, best);
  return best ? <BestLabel standardText={text} /> : <>{text}</>;
}

function CheckIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0">
      <path d="M2.5 6.5 5 9l4.5-6" />
    </svg>
  );
}

/**
 * F08: a best price, spelled out. In Clear Mode a check icon and `clearText` ("Best price" by default) in the text
 * colour, marked `data-best`; in standard mode `standardText` exactly as before.
 */
export function BestLabel({ standardText, clearText = "Best price", className }: { standardText: ReactNode; clearText?: ReactNode; className?: string }) {
  if (useDisplayMode() !== "clear") return <>{standardText}</>;
  return (
    <span data-best="" className={clsx("items-center gap-1 text-ink", className ?? "inline-flex")}>
      <CheckIcon />
      {clearText}
    </span>
  );
}

// American and Decimal keep the lower-case text (shown capitalised) they had before P0.4, so with the flag off the
// toggle's text and accessible names are what they were.
const LABELS: Record<OddsFormat, string> = { american: "american", decimal: "decimal", implied_probability: "Implied %" };

export function OddsFormatToggle() {
  const { format, setFormat, available, offerImplied } = useOddsFormat();
  const noteId = useId();
  const options: OddsFormat[] = offerImplied ? ["american", "decimal", "implied_probability"] : ["american", "decimal"];
  return (
    <div role="group" aria-label="Odds format" aria-describedby={available ? undefined : noteId} className="flex rounded-full border border-line p-0.5 text-xs">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={format === option}
          disabled={!available}
          onClick={() => setFormat(option)}
          className={clsx(
            "min-h-8 rounded-full px-3 font-medium whitespace-nowrap capitalize",
            "disabled:cursor-not-allowed disabled:opacity-60",
            format === option ? "bg-ink text-bg" : "text-muted hover:text-ink",
          )}
        >
          {LABELS[option]}
        </button>
      ))}
      {available ? null : (
        <span id={noteId} className="sr-only">
          {PROFILE_NOT_LOADED}
        </span>
      )}
    </div>
  );
}

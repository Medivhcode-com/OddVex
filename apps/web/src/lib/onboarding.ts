/**
 * Pure rules for Import-First Setup (F14): where sign-up goes next, what the review form starts with and what Save
 * sends. No team matching, no median, no odds arithmetic: the API proposes, this decides which of the user's choices
 * differ from what is stored. Tested in `onboarding.test.ts`.
 */
import type { Schemas } from "@oddvex/types";
import { formatDay } from "@/lib/format";
import { withNext } from "@/lib/safe-next";

export type Proposal = Schemas["OnboardingProposalOut"];
export type ConfirmBody = Schemas["OnboardingConfirmIn"];
export type ConfirmAnswer = Schemas["OnboardingConfirmOut"];
type Profile = Schemas["ProfileSettingsOut"];
type UnitSize = Schemas["UnitSizeProposalOut"];

/** Both flags must be on: the flow stores profile settings (P0.4). */
export const ONBOARDING_FLAGS = ["onboarding", "profile_settings"] as const;
export const ONBOARDING_FEATURE = "onboarding";
export const WELCOME_PATH = "/app/welcome";
/** The most a unit size can be (`ProfileSettingsOptionsOut.max_unit_size` says the same). */
export const MAX_UNIT_SIZE = 1_000_000;

export const COPY = {
  title: "Set up OddVex from your bets",
  intro: "Connect a sportsbook account or paste one bet slip. OddVex suggests a few settings from it, and you choose what to save. Nothing is saved until you press Save.",
  connectTitle: "Connect a sportsbook account",
  connectAction: "Connect and import",
  pasteTitle: "Paste one bet slip",
  pasteHint: "The text is read once and not kept.",
  pasteAction: "Read this slip",
  skip: "Skip for now",
  importTitle: "Importing your bets",
  reviewTitle: "Review the suggestions",
  reviewIntro: "Untick anything you do not want. Only what is shown ticked or filled in here is saved.",
  stateLegend: "Your state",
  stateNote: "Choose the state you are in. OddVex uses it to hide what does not apply there. It does not check your location.",
  booksLegend: "Sportsbooks",
  teamsLegend: "Teams to follow",
  unitLabel: "Usual stake (US dollars)",
  save: "Save and go to Today",
  saveOnly: "Save",
  saving: "Saving",
  noBooks: "No sportsbook from these bets matches one OddVex lists.",
  noTeams: "No team was found in these bets.",
  unitEmpty: "Leave it empty to save no usual stake. An empty field clears one already saved.",
} as const;

type Flags = Record<string, boolean>;

/** True only when every flag the flow needs is explicitly on. */
export function onboardingOn(flags: Flags): boolean {
  return ONBOARDING_FLAGS.every((key) => flags[key] === true);
}

/**
 * Where sign-up goes: the welcome page (which goes on to `next` when skipped) while the flags are on, else `next`
 * as before. A failed flag read gives `{}`, so the old redirect is kept. `next` is already a same-site path.
 */
export function afterSignupPath(flags: Flags, next: string): string {
  if (!onboardingOn(flags)) return next;
  return withNext(WELCOME_PATH, next) ?? next;
}

/** The Save button names Today only while the `today` flag is on; Save goes to `/app` either way. */
export function saveLabel(flags: Flags): string {
  return flags.today === true ? COPY.save : COPY.saveOnly;
}

/** The review form: the stored state, every proposed book and team ticked, the proposed stake. */
export type Review = { state: Profile["state"]; books: string[]; teams: string[]; unit: string };

export function initialReview(proposal: Proposal, profile: Profile): Review {
  const amount = proposal.unit_size.amount;
  return {
    state: profile.state,
    books: proposal.books.map((book) => book.key),
    teams: proposal.teams.map((team) => team.team_id),
    unit: amount === null ? (profile.unit_size === null ? "" : profile.unit_size.toFixed(2)) : amount.toFixed(2),
  };
}

/** Adds or removes `key` from a ticked list, keeping the order it was offered in. */
export function toggle(list: readonly string[], key: string, on: boolean, order: readonly string[]): string[] {
  const wanted = new Set(list);
  if (on) wanted.add(key);
  else wanted.delete(key);
  return order.filter((item) => wanted.has(item));
}

/** Dollars with at most two decimals, as a unit size is stored (the API refuses fractions of a cent). */
const AMOUNT = /^(\d+(\.\d{0,2})?|\.\d{1,2})$/;
/** Commas only as thousands separators ("1,250", "1,000,000"), so "1,2,3" is refused rather than read as 123. */
const GROUPED = /^\d{1,3}(,\d{3})+(\.\d*)?$/;

/** The stake text as a number, null for empty, or an error sentence. Display parsing only. */
export function parseUnit(text: string): { value: number | null } | { error: string } {
  const raw = text.trim().replace(/^\$\s*/, "");
  if (raw === "") return { value: null };
  const cleaned = raw.includes(",") && GROUPED.test(raw) ? raw.replace(/,/g, "") : raw;
  if (!AMOUNT.test(cleaned)) return { error: "Enter an amount in dollars and cents, like 25 or 22.50." };
  const value = Number(cleaned);
  if (!Number.isFinite(value) || value <= 0) return { error: "Enter an amount greater than zero, or leave it empty." };
  if (value > MAX_UNIT_SIZE) return { error: "Enter an amount of $1,000,000 or less." };
  return { value };
}

/**
 * What Save sends: the profile fields whose value differs from the stored profile, the ticked books (added to the
 * books already held, never replacing them) and the ticked teams. `body` is null when nothing would be sent, and
 * then no request is made.
 */
export function confirmBody(review: Review, profile: Profile): { body: ConfirmBody | null } | { error: string } {
  const unit = parseUnit(review.unit);
  if ("error" in unit) return unit;
  const fields: NonNullable<ConfirmBody["profile"]> = {};
  if (review.state !== profile.state) fields.state = review.state;
  if (unit.value !== profile.unit_size) fields.unit_size = unit.value;
  const body: ConfirmBody = {};
  if (Object.keys(fields).length) body.profile = fields;
  if (review.books.length) body.books_add = [...review.books];
  if (review.teams.length) body.watchlist = review.teams.map((ref_id) => ({ kind: "team" as const, ref_id }));
  return { body: Object.keys(body).length ? body : null };
}

/** Where the proposed stake came from, in words: "From your last 10 bets, placed between Feb 21 and Mar 12." */
export function unitSource(unit: UnitSize, source: Proposal["source"]): string {
  if (unit.amount === null) {
    if (unit.reason === "out_of_range") return "The middle stake of these bets is outside what can be saved, so no stake is suggested.";
    return source === "slip" ? "The slip shows no stake, so no stake is suggested." : "These bets show no stake, so no stake is suggested.";
  }
  if (source === "slip") return "From 1 bet slip.";
  const n = unit.sample_size;
  const bets = `From your last ${n} ${n === 1 ? "bet" : "bets"}`;
  if (unit.bets_from === null || unit.bets_to === null) return `${bets}.`;
  const from = formatDay(unit.bets_from);
  const to = formatDay(unit.bets_to);
  return from === to ? `${bets}, placed on ${from}.` : `${bets}, placed between ${from} and ${to}.`;
}

export function booksHeldNote(count: number): string | null {
  if (count <= 0) return null;
  return count === 1 ? "1 of your books is already saved." : `${count} of your books are already saved.`;
}

export function teamsWatchedNote(count: number): string | null {
  if (count <= 0) return null;
  return count === 1 ? "1 team from your bets is already followed." : `${count} teams from your bets are already followed.`;
}

/** "Also in your bets: 14 more teams." for what the proposal counted and did not list. */
export function moreNote(count: number, one: string, many: string): string | null {
  if (count <= 0) return null;
  return `Also in your bets: ${count} more ${count === 1 ? one : many}.`;
}

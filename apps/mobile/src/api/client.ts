import type {
  AlertCreate,
  AlertEvaluation,
  AlertRule,
  AlertState,
  AssistantReply,
  AuthResponse,
  BlockEntry,
  BlockState,
  CommentPage,
  CommunityPick,
  CommunityGuidelines,
  CommunityProfile,
  FeedScope,
  FollowState,
  Leaderboard,
  LeaderboardWindow,
  LikeState,
  MyCommunityProfile,
  PickComment,
  PickCreate,
  PickPage,
  PickStatus,
  ProfileUpsert,
  Report,
  ReportCreate,
  ScorecardIndex,
  ScorecardRecordPage,
  ScorecardSeries,
  AutoSettle,
  Bet,
  BetAnalytics,
  BetCreate,
  BetSettle,
  BetSummary,
  BetTag,
  BetTagConditions,
  BetTagList,
  BetTagRule,
  BetTagRuleApply,
  BetTagRuleCreated,
  BetTagsOfBet,
  BetUpdate,
  Book,
  ClvResult,
  ConvertResult,
  EmailVerification,
  Entitlements,
  EventDetail,
  EventStatus,
  EventSummary,
  EvResult,
  Flags,
  League,
  Market,
  Message,
  Meta,
  Notification,
  NotificationList,
  NotificationPreferences,
  NotificationPreferencesUpdate,
  NoVigResult,
  OddsComparison,
  OnboardingConfirm,
  OnboardingConfirmAnswer,
  OnboardingProposal,
  OnboardingProposalRequest,
  ParlayRequest,
  ParlayResult,
  PasswordResetConfirm,
  PasswordResetRequest,
  Profile,
  ProfileOptions,
  ProfileUpdate,
  PropAnalysis,
  PropBoardRow,
  PropSplit,
  PropWindow,
  QuietMode,
  RecordsOverview,
  SearchRefine,
  SearchResult,
  StakeReminder,
  SyncConnection,
  SyncDelete,
  LeakBreakdown,
  LeakWeek,
  SyncInbox,
  SyncInboxResolution,
  SyncInboxResolutionPage,
  SyncProvider,
  SyncRun,
  TagResults,
  TaxYearReport,
  User,
  ValueScreen,
  Today,
  WatchItem,
  WatchKind,
} from '@/api/types';

import { isDollarRequest, withDollarView } from '@/api/dollar-view';
import { isSurfacePath } from '@/api/surface-paths';

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '');

const TIMEOUT_MS = 8000;

/**
 * The API answered, but with an error. `code`, `message` and the optional `details` come from its
 * `{error:{code,message,details}}` envelope.
 */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/** The API could not be reached at all: no network, wrong address, or no answer in time. */
export class ApiUnavailableError extends Error {
  constructor() {
    super('The OddVex data service is not reachable.');
    this.name = 'ApiUnavailableError';
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const parts: string[] = [];
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`);
  }
  return parts.length ? `${path}?${parts.join('&')}` : path;
}

// The bearer token lives in memory here and in SecureStore (see src/session/store.ts). The session provider
// is the only caller of these two setters.
let authToken: string | null = null;
let unauthorizedHandler: ((error: ApiError) => void) | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

export function getAuthToken(): string | null {
  return authToken;
}

// Dollar View (F06): set by the profile provider from the document it holds, as it renders, so the requests of the
// screens below it (which refetch when the setting changes, see `useResource`) already carry it.
let dollarView = false;

export function setDollarView(on: boolean): void {
  dollarView = on;
}

// Until the session provider has read the saved session at launch, the app does not know whether it holds a token.
// A request that sends the token when there is one (`optional`, which every opportunity surface is) waits for that
// read, so it never goes out anonymous for a signed-in user: the API's suppression hook (P0.6) must know who is asking,
// or a user in Quiet Mode (F11) would be sent current prices at app launch. Public and `required` requests do not wait.
let sessionPending: { promise: Promise<void>; release: () => void } | null = null;

/**
 * Holds every `optional` request until the returned function is called (the session provider calls it once the saved
 * session is read, or when it unmounts). Calling it again while a hold is in place returns the same release.
 */
export function holdUntilSessionKnown(): () => void {
  if (sessionPending) return sessionPending.release;
  let resolve: () => void = () => {};
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  const entry = {
    promise,
    release: () => {
      if (sessionPending === entry) sessionPending = null;
      resolve();
    },
  };
  sessionPending = entry;
  return entry.release;
}

/** Waits for the launch-time session read, if one is under way. Aborting `signal` rejects with its reason. */
function sessionKnown(signal?: AbortSignal): Promise<void> | null {
  const pending = sessionPending;
  if (!pending) return null;
  if (!signal) return pending.promise;
  return new Promise<void>((resolve, reject) => {
    const onAbort = () => reject(signal.reason);
    if (signal.aborted) return onAbort();
    signal.addEventListener('abort', onAbort, { once: true });
    pending.promise.then(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    });
  });
}

/**
 * Called when the API rejects the token the app holds (401 on a request that sent it). The error says why:
 * an expired or replaced token, or `account_suspended`.
 */
export function setUnauthorizedHandler(handler: ((error: ApiError) => void) | null): void {
  unauthorizedHandler = handler;
}

async function parseError(response: Response): Promise<ApiError> {
  let code = 'http_error';
  let message = `Request failed (${response.status}).`;
  let details: unknown;
  try {
    const body = await response.json();
    if (body?.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      details = body.error.details ?? undefined;
    }
  } catch {
    // Not JSON. Keep the generic message.
  }
  return new ApiError(response.status, code, message, details);
}

type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
  /**
   * `none`: public data, no token sent. `required`: the user's own data; fails without a token.
   * `optional`: sends the token when there is one (the assistant answers more when it knows who is asking).
   */
  auth?: 'none' | 'required' | 'optional';
  /** A 401 to this request is not reported to the unauthorized handler. Only log out uses it. */
  quietUnauthorized?: boolean;
};

/**
 * One JSON request. Nothing is cached: prices are live by nature.
 * Aborting `signal` rejects with the abort error so callers can tell "cancelled" from "unreachable".
 */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  // An opportunity surface gets the token whenever the app holds one (P0.6): the API's suppression hook needs to know
  // who is looking, so a user in Quiet Mode is not shown prices. Public data routes still answer without one.
  const auth = (options.auth ?? 'none') === 'none' && isSurfacePath(path) ? 'optional' : (options.auth ?? 'none');
  if (auth === 'optional') {
    const waiting = sessionKnown(options.signal);
    if (waiting) await waiting;
  }
  const token = auth === 'none' ? null : authToken;
  if (auth === 'required' && !token) throw new ApiError(401, 'not_logged_in', 'Log in to continue.');

  const controller = new AbortController();
  const outer = options.signal;
  const forwardAbort = () => controller.abort();
  if (outer?.aborted) controller.abort();
  outer?.addEventListener('abort', forwardAbort);
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  const headers: Record<string, string> = { accept: 'application/json' };
  if (options.body !== undefined) headers['content-type'] = 'application/json';
  if (token) headers.authorization = `Bearer ${token}`;

  const method = options.method ?? (options.body === undefined ? 'GET' : 'POST');
  // One of the 18 Dollar View requests asks for the amounts while the account's profile holds `dollar_view: true`.
  let url = withQuery(path, options.query);
  if (dollarView && isDollarRequest(method, path)) url = withDollarView(url);

  let response: Response;
  try {
    response = await fetch(`${API_URL}${url}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
  } catch (error) {
    if (outer?.aborted) throw error;
    throw new ApiUnavailableError();
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener('abort', forwardAbort);
  }

  if (!response.ok) {
    const error = await parseError(response);
    // Only a rejected token ends the session, and only if it is still the one in use.
    if (response.status === 401 && token && token === authToken && !options.quietUnauthorized) unauthorizedHandler?.(error);
    throw error;
  }
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(response.status, 'invalid_response', 'The data service sent a response the app could not read.');
  }
}

export function apiGet<T>(path: string, options: { query?: Query; signal?: AbortSignal } = {}): Promise<T> {
  return apiRequest<T>(path, options);
}

const id = encodeURIComponent;

// Public research data

export function getMeta(signal?: AbortSignal): Promise<Meta> {
  return apiGet<Meta>('/v1/meta', { signal });
}

export function getLeagues(signal?: AbortSignal): Promise<League[]> {
  return apiGet<League[]>('/v1/leagues', { signal });
}

export function getSportsbooks(signal?: AbortSignal): Promise<Book[]> {
  return apiGet<Book[]>('/v1/sportsbooks', { signal });
}

export function getEvents(
  filters: { league?: string | null; status?: EventStatus | null } = {},
  signal?: AbortSignal,
): Promise<EventSummary[]> {
  return apiGet<EventSummary[]>('/v1/events', { query: { league: filters.league, status: filters.status }, signal });
}

/** `provenance: true` (explanation mode, F07) adds the record behind each number (P0.2). */
type Explaining = { provenance?: boolean };

export function getEvent(eventId: string, signal?: AbortSignal, explaining: Explaining = {}): Promise<EventDetail> {
  return apiGet<EventDetail>(`/v1/events/${id(eventId)}`, { query: { provenance: explaining.provenance || undefined }, signal });
}

export function getEventOdds(
  eventId: string,
  market: Market,
  signal?: AbortSignal,
  explaining: Explaining = {},
): Promise<OddsComparison> {
  return apiGet<OddsComparison>(`/v1/events/${id(eventId)}/odds`, {
    query: { market, provenance: explaining.provenance || undefined },
    signal,
  });
}

export function getProps(league?: string | null, signal?: AbortSignal, explaining: Explaining = {}): Promise<PropBoardRow[]> {
  return apiGet<PropBoardRow[]>('/v1/props', { query: { league, provenance: explaining.provenance || undefined }, signal });
}

/** `trendStress` asks for the trend stress test (F10); send it only while the `trend_stress` flag is on. */
export function getPlayerProps(
  playerId: string,
  filters: { market?: string | null; window?: PropWindow; split?: PropSplit; trendStress?: boolean } = {},
  signal?: AbortSignal,
  explaining: Explaining = {},
): Promise<PropAnalysis> {
  return apiGet<PropAnalysis>(`/v1/players/${id(playerId)}/props`, {
    query: {
      market: filters.market,
      window: filters.window,
      split: filters.split,
      provenance: explaining.provenance || undefined,
      ...(filters.trendStress ? { trend_stress: 'true' } : {}),
    },
    signal,
  });
}

// Account

export function login(email: string, password: string): Promise<AuthResponse> {
  return apiRequest<AuthResponse>('/v1/auth/login', { body: { email, password } });
}

export function register(input: { email: string; password: string; display_name: string }): Promise<AuthResponse> {
  return apiRequest<AuthResponse>('/v1/auth/register', { body: { ...input, age_confirmed: true } });
}

/**
 * Ends every session of the account, on every device: each token issued before this call is rejected from
 * then on. There are no per-device sessions to end one at a time. The caller clears the stored token whether
 * or not this succeeds, so a rejected token here is not treated as a surprise sign-out.
 */
export function logout(): Promise<void> {
  return apiRequest<void>('/v1/auth/logout', { method: 'POST', auth: 'required', quietUnauthorized: true });
}

/** Every known feature flag and whether it is on. Public. */
export async function getFlags(signal?: AbortSignal): Promise<Flags> {
  return (await apiGet<{ flags: Flags }>('/v1/flags', { signal })).flags;
}

/** Best price against the consensus of the other books. Behind the `value_screen` flag. */
export function getValueScreen(
  filters: { league?: string | null; market?: Market | null; minEdge?: number | null; stress?: boolean } = {},
  signal?: AbortSignal,
  explaining: Explaining = {},
): Promise<ValueScreen> {
  return apiGet<ValueScreen>('/v1/value', {
    // `stress` (F09) only while the `consensus_stress` flag is on: otherwise today's request.
    query: {
      league: filters.league,
      market: filters.market,
      min_edge: filters.minEdge || undefined,
      provenance: explaining.provenance || undefined,
      stress: filters.stress ? 'true' : undefined,
    },
    signal,
  });
}

// Open scorecards (F12): public, behind the `open_scorecards` flag. The series and records routes are opportunity
// surfaces, so they carry the token when the app holds one (a user in Quiet Mode gets no figures and no records).

export function getScorecards(signal?: AbortSignal): Promise<ScorecardIndex> {
  return apiGet<ScorecardIndex>('/v1/scorecards', { signal });
}

export function getScorecardSeries(signalKey: string, seriesId: number, signal?: AbortSignal): Promise<ScorecardSeries> {
  return apiGet<ScorecardSeries>(`/v1/scorecards/${id(signalKey)}/series/${seriesId}`, { signal });
}

export function getScorecardRecords(
  signalKey: string,
  seriesId: number,
  before?: number | null,
  signal?: AbortSignal,
): Promise<ScorecardRecordPage> {
  return apiGet<ScorecardRecordPage>(`/v1/scorecards/${id(signalKey)}/series/${seriesId}/records`, {
    query: { before: before ?? undefined, limit: 50 },
    signal,
  });
}

/** 403 `plan_required`: the caller's plan does not include the feature. */
export function isPlanRequired(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403 && error.code === 'plan_required';
}

export function getMe(signal?: AbortSignal): Promise<User> {
  return apiRequest<User>('/v1/me', { auth: 'required', signal });
}

/** The API signs out every earlier session and answers with a fresh token. */
export function changePassword(currentPassword: string, newPassword: string): Promise<AuthResponse> {
  return apiRequest<AuthResponse>('/v1/me/password', {
    auth: 'required',
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export function deleteAccount(): Promise<void> {
  return apiRequest<void>('/v1/me', { method: 'DELETE', auth: 'required' });
}

/** The plan and what it includes. `preview` is true while plans are not enforced. There is no purchase route. */
export function getEntitlements(signal?: AbortSignal): Promise<Entitlements> {
  return apiRequest<Entitlements>('/v1/me/entitlements', { auth: 'required', signal });
}

// Email flows, behind the `email_flows` flag. The API queues the message in an outbox; in this preview no
// email is actually sent.

export function requestEmailVerification(): Promise<Message> {
  return apiRequest<Message>('/v1/auth/verify-email/request', { method: 'POST', auth: 'required', body: {} });
}

/** No sign-in needed: the token from the link identifies the account. It works once. */
export function confirmEmailVerification(token: string): Promise<EmailVerification> {
  return apiRequest<EmailVerification>('/v1/auth/verify-email/confirm', { body: { token } });
}

/** Always answers the same way, whether or not an account exists for the address. */
export function requestPasswordReset(email: string): Promise<Message> {
  const body: PasswordResetRequest = { email };
  return apiRequest<Message>('/v1/auth/password-reset/request', { body });
}

/** Signs out every earlier session and returns no token: the user logs in again with the new password. */
export function confirmPasswordReset(token: string, newPassword: string): Promise<void> {
  const body: PasswordResetConfirm = { token, new_password: newPassword };
  return apiRequest<void>('/v1/auth/password-reset/confirm', { body });
}

// Bet tracker

/**
 * The user's bets, most recently placed first. `status` narrows to open (`pending`) or settled bets; `limit`
 * (the API allows up to 1,000 and defaults to 500) and `offset` page through them. `include_tags` and `tag` are
 * F15's (bet tags on only): left out, the request is exactly the one before bet tags.
 */
export function getBets(
  filters: { status?: 'pending' | 'settled'; limit?: number; offset?: number } & BetTagQuery = {},
  signal?: AbortSignal,
): Promise<Bet[]> {
  return apiRequest<Bet[]>('/v1/bets', {
    auth: 'required',
    query: { status: filters.status, limit: filters.limit, offset: filters.offset, include_tags: filters.include_tags, tag: filters.tag },
    signal,
  });
}

/**
 * F15's additions to a `/v1/bets` read: each bet's `tag_ids`, and only the bets carrying one tag. A tag is asked for
 * only together with `include_tags`, so `betTagKey` names every read apart and one list is never shown for another.
 */
export type BetTagQuery = { include_tags?: undefined; tag?: undefined } | { include_tags: true; tag?: string };

export function getBetSummary(signal?: AbortSignal): Promise<BetSummary> {
  return apiRequest<BetSummary>('/v1/bets/summary', { auth: 'required', signal });
}

/** The records pack overview: tax years, statements and limits. Behind the `records_pack` flag (F05). */
export function getRecordsOverview(timeZone: string, signal?: AbortSignal): Promise<RecordsOverview> {
  return apiRequest<RecordsOverview>(`/v1/records?tz=${encodeURIComponent(timeZone)}`, { auth: 'required', signal });
}

/** One tax year's winnings and losses by sportsbook and day, computed by the API. Behind `records_pack`. */
export function getTaxYearReport(year: number, timeZone: string, signal?: AbortSignal): Promise<TaxYearReport> {
  return apiRequest<TaxYearReport>(`/v1/records/tax-years/${year}?tz=${encodeURIComponent(timeZone)}`, { auth: 'required', signal });
}

/** Breakdowns of the user's settled bets. Behind the `tracker_analytics` flag. */
export function getBetAnalytics(signal?: AbortSignal): Promise<BetAnalytics> {
  return apiRequest<BetAnalytics>('/v1/bets/analytics', { auth: 'required', signal });
}

/**
 * Records a bet. Send `client_request_id` (see `src/utils/request-id.ts`) and send the same id again when retrying
 * a save whose answer did not arrive: the API then answers 200 with the bet it stored the first time instead of
 * saving it twice. A first save answers 201. Both resolve with the bet.
 */
export function createBet(bet: BetCreate): Promise<Bet> {
  return apiRequest<Bet>('/v1/bets', { auth: 'required', body: bet });
}

export function updateBet(betId: string, patch: BetUpdate): Promise<Bet> {
  return apiRequest<Bet>(`/v1/bets/${id(betId)}`, { method: 'PATCH', auth: 'required', body: patch });
}

export function settleBet(betId: string, settlement: BetSettle): Promise<Bet> {
  return apiRequest<Bet>(`/v1/bets/${id(betId)}/settle`, { auth: 'required', body: settlement });
}

export function deleteBet(betId: string): Promise<void> {
  return apiRequest<void>(`/v1/bets/${id(betId)}`, { method: 'DELETE', auth: 'required' });
}

export function autoSettleBets(): Promise<AutoSettle> {
  return apiRequest<AutoSettle>('/v1/bets/auto-settle', { method: 'POST', auth: 'required', body: {} });
}

// Watchlist

export async function getWatchlist(signal?: AbortSignal): Promise<WatchItem[]> {
  return (await apiRequest<{ items: WatchItem[] }>('/v1/watchlist', { auth: 'required', signal })).items;
}

export function getWatchlistEvents(signal?: AbortSignal): Promise<EventSummary[]> {
  return apiRequest<EventSummary[]>('/v1/watchlist/events', { auth: 'required', signal });
}

/** Today (F04), behind the `today` flag. `research` is the game or player last opened on this device. */
export function getToday(research: string | null, signal?: AbortSignal): Promise<Today> {
  return apiRequest<Today>('/v1/me/today', { auth: 'required', query: { research }, signal });
}

export function follow(kind: WatchKind, refId: string): Promise<WatchItem> {
  return apiRequest<WatchItem>('/v1/watchlist', { auth: 'required', body: { kind, ref_id: refId } });
}

export function unfollow(itemId: string): Promise<void> {
  return apiRequest<void>(`/v1/watchlist/${id(itemId)}`, { method: 'DELETE', auth: 'required' });
}

// Calculators. Every number comes back from the API's quant engine.

type OddsInput = { odds: string; odds_format: 'american' | 'decimal' | 'fractional' };

export function quantConvert(body: OddsInput): Promise<ConvertResult> {
  return apiRequest<ConvertResult>('/v1/quant/convert', { body });
}

export function quantNoVig(body: { odds: string[]; odds_format: OddsInput['odds_format'] }): Promise<NoVigResult> {
  return apiRequest<NoVigResult>('/v1/quant/no-vig', { body });
}

export function quantEv(body: OddsInput & { win_probability: number; stake: number }): Promise<EvResult> {
  return apiRequest<EvResult>('/v1/quant/ev', { body });
}

export function quantClv(
  body: OddsInput & { closing_odds: string; closing_opposite_odds: string | null },
): Promise<ClvResult> {
  return apiRequest<ClvResult>('/v1/quant/clv', { body });
}

export function quantParlay(body: ParlayRequest): Promise<ParlayResult> {
  return apiRequest<ParlayResult>('/v1/quant/parlay', { body });
}

// Assistant

export function askAssistant(message: string): Promise<AssistantReply> {
  return apiRequest<AssistantReply>('/v1/assistant/query', { auth: 'optional', body: { message } });
}

// Market search (F13)

/**
 * Finds the market a phrase names. The phrase goes in the POST body, never in the URL: free text can hold a
 * crisis disclosure, and URLs are logged by the shared proxy. The pins come back unchanged from a choice's
 * `refine`, two team ids as a list. The token goes when there is one.
 */
export function searchMarkets(input: { q: string } & Partial<SearchRefine>, signal?: AbortSignal): Promise<SearchResult> {
  const body = { q: input.q, player_id: input.player_id ?? null, team_id: [...(input.team_id ?? [])], event_id: input.event_id ?? null };
  return apiRequest<SearchResult>('/v1/search/markets', { method: 'POST', auth: 'optional', body, signal });
}

// Sportsbook sync (mock provider only)

export function getSyncProviders(signal?: AbortSignal): Promise<SyncProvider[]> {
  return apiRequest<SyncProvider[]>('/v1/sync/providers', { auth: 'required', signal });
}

export function getSyncConnections(signal?: AbortSignal): Promise<SyncConnection[]> {
  return apiRequest<SyncConnection[]>('/v1/sync/connections', { auth: 'required', signal });
}

export function createSyncConnection(provider: string): Promise<SyncConnection> {
  return apiRequest<SyncConnection>('/v1/sync/connections', { auth: 'required', body: { provider } });
}

export function runSync(connectionId: string): Promise<SyncRun> {
  return apiRequest<SyncRun>(`/v1/sync/connections/${id(connectionId)}/sync`, {
    method: 'POST',
    auth: 'required',
    body: {},
  });
}

export function deleteSyncConnection(connectionId: string): Promise<SyncDelete> {
  return apiRequest<SyncDelete>(`/v1/sync/connections/${id(connectionId)}`, {
    method: 'DELETE',
    auth: 'required',
    query: { delete_data: true },
  });
}

// Leak Report (F03), behind the `leak_report` and `snapshot_archive` flags. The API computes every figure and decides
// the week navigation; the screen only follows `previous_week` and `next_week`.

export function getLeakReport(week?: string | null, signal?: AbortSignal): Promise<LeakWeek> {
  return apiRequest<LeakWeek>('/v1/leak-report', { auth: 'required', signal, query: week ? { week } : undefined });
}

export function getLeakBreakdown(week?: string | null, signal?: AbortSignal): Promise<LeakBreakdown> {
  return apiRequest<LeakBreakdown>('/v1/leak-report/breakdown', { auth: 'required', signal, query: week ? { week } : undefined });
}

// Sync and settlement inbox (F02), behind the `sync_inbox` flag. The POST is the confirmation; only the user's
// OddVex record changes.

export function getSyncInbox(signal?: AbortSignal): Promise<SyncInbox> {
  return apiRequest<SyncInbox>('/v1/sync/inbox', { auth: 'required', signal, query: { limit: 200 } });
}

export function correctInboxException(exceptionId: string): Promise<SyncInboxResolution> {
  return apiRequest<SyncInboxResolution>(`/v1/sync/inbox/exceptions/${id(exceptionId)}/correct`, { method: 'POST', auth: 'required' });
}

export function dismissInboxException(exceptionId: string): Promise<SyncInboxResolution> {
  return apiRequest<SyncInboxResolution>(`/v1/sync/inbox/exceptions/${id(exceptionId)}/dismiss`, { method: 'POST', auth: 'required' });
}

export function getInboxResolutions(signal?: AbortSignal): Promise<SyncInboxResolutionPage> {
  return apiRequest<SyncInboxResolutionPage>('/v1/sync/inbox/resolutions', { auth: 'required', signal, query: { limit: 50 } });
}

export function revertInboxResolution(resolutionId: string): Promise<SyncInboxResolution> {
  return apiRequest<SyncInboxResolution>(`/v1/sync/inbox/resolutions/${id(resolutionId)}/revert`, { method: 'POST', auth: 'required' });
}

// Bet tags (F15), behind the `bet_tags` flag (404 `feature_disabled` while it is off). The API decides what the
// plan allows and answers with a message to show as it is. CSV export and import are on the web only.

export function getBetTags(signal?: AbortSignal): Promise<BetTagList> {
  return apiRequest<BetTagList>('/v1/bet-tags', { auth: 'required', signal });
}

export function createBetTag(name: string): Promise<BetTag> {
  return apiRequest<BetTag>('/v1/bet-tags', { auth: 'required', body: { name } });
}

export function renameBetTag(tagId: string, name: string): Promise<BetTag> {
  return apiRequest<BetTag>(`/v1/bet-tags/${id(tagId)}`, { method: 'PATCH', auth: 'required', body: { name } });
}

export function deleteBetTag(tagId: string): Promise<void> {
  return apiRequest<void>(`/v1/bet-tags/${id(tagId)}`, { method: 'DELETE', auth: 'required' });
}

/** Replaces the bet's tags (at most 5; `[]` removes them all). */
export function setBetTags(betId: string, tagIds: readonly string[]): Promise<BetTagsOfBet> {
  return apiRequest<BetTagsOfBet>(`/v1/bets/${id(betId)}/tags`, { method: 'PUT', auth: 'required', body: { tag_ids: tagIds } });
}

export function getBetTagRules(signal?: AbortSignal): Promise<BetTagRule[]> {
  return apiRequest<BetTagRule[]>('/v1/bet-tags/rules', { auth: 'required', signal });
}

/** A bulk rule. With `apply_to_existing` the matching bets already in the account are tagged too. */
export function createBetTagRule(tagId: string, conditions: BetTagConditions): Promise<BetTagRuleCreated> {
  return apiRequest<BetTagRuleCreated>('/v1/bet-tags/rules', {
    auth: 'required',
    body: { tag_id: tagId, conditions, apply_to_existing: true },
  });
}

export function deleteBetTagRule(ruleId: string): Promise<void> {
  return apiRequest<void>(`/v1/bet-tags/rules/${id(ruleId)}`, { method: 'DELETE', auth: 'required' });
}

export function applyBetTagRule(ruleId: string): Promise<BetTagRuleApply> {
  return apiRequest<BetTagRuleApply>(`/v1/bet-tags/rules/${id(ruleId)}/apply`, { auth: 'required', body: {} });
}

/** ROI, its 95% range and average CLV per tag (`tracker.tag_results`); every figure is the API's. */
export function getTagResults(signal?: AbortSignal): Promise<TagResults> {
  return apiRequest<TagResults>('/v1/bet-tags/results', { auth: 'required', signal });
}

// Alerts and notifications. In-app only: there is no push, and no background worker. The API evaluates the
// user's alert rules when the app reads the notifications or the unread count, or calls `evaluateAlerts`.

export async function getAlerts(state?: AlertState | null, signal?: AbortSignal): Promise<AlertRule[]> {
  return (await apiRequest<{ items: AlertRule[] }>('/v1/alerts', { auth: 'required', query: { state }, signal })).items;
}

/** 201 for a new rule; 200 with the existing rule when an identical active one is already there. */
export function createAlert(rule: AlertCreate): Promise<AlertRule> {
  return apiRequest<AlertRule>('/v1/alerts', { auth: 'required', body: rule });
}

/** `paused` pauses an active rule. `active` resumes a paused rule or sets a triggered one again. */
export function updateAlert(alertId: string, state: 'active' | 'paused'): Promise<AlertRule> {
  return apiRequest<AlertRule>(`/v1/alerts/${id(alertId)}`, { method: 'PATCH', auth: 'required', body: { state } });
}

export function deleteAlert(alertId: string): Promise<void> {
  return apiRequest<void>(`/v1/alerts/${id(alertId)}`, { method: 'DELETE', auth: 'required' });
}

export function evaluateAlerts(): Promise<AlertEvaluation> {
  return apiRequest<AlertEvaluation>('/v1/alerts/evaluate', { method: 'POST', auth: 'required', body: {} });
}

export function getNotifications(
  filters: { unread?: boolean; limit?: number; before?: string | null } = {},
  signal?: AbortSignal,
): Promise<NotificationList> {
  return apiRequest<NotificationList>('/v1/notifications', {
    auth: 'required',
    query: { unread: filters.unread, limit: filters.limit, before: filters.before },
    signal,
  });
}

export async function getUnreadCount(signal?: AbortSignal): Promise<number> {
  return (await apiRequest<{ unread_count: number }>('/v1/notifications/unread-count', { auth: 'required', signal })).unread_count;
}

export function markNotificationRead(notificationId: string): Promise<Notification> {
  return apiRequest<Notification>(`/v1/notifications/${id(notificationId)}/read`, { method: 'POST', auth: 'required', body: {} });
}

export function markAllNotificationsRead(): Promise<{ updated: number }> {
  return apiRequest<{ updated: number }>('/v1/notifications/read-all', { method: 'POST', auth: 'required', body: {} });
}

export function deleteNotification(notificationId: string): Promise<void> {
  return apiRequest<void>(`/v1/notifications/${id(notificationId)}`, { method: 'DELETE', auth: 'required' });
}

export function getNotificationPreferences(signal?: AbortSignal): Promise<NotificationPreferences> {
  return apiRequest<NotificationPreferences>('/v1/me/notification-preferences', { auth: 'required', signal });
}

/** Sends only the kinds that changed; the API leaves the others alone. */
export function updateNotificationPreferences(update: NotificationPreferencesUpdate): Promise<NotificationPreferences> {
  return apiRequest<NotificationPreferences>('/v1/me/notification-preferences', { method: 'PUT', auth: 'required', body: update });
}

export function getStakeReminder(signal?: AbortSignal): Promise<StakeReminder> {
  return apiRequest<StakeReminder>('/v1/me/stake-reminder', { auth: 'required', signal });
}

/** A weekly amount, or `null` to turn the reminder off. A reminder, never a limit: bets are always saved. */
export function setStakeReminder(weeklyStakeThreshold: number | null): Promise<StakeReminder> {
  return apiRequest<StakeReminder>('/v1/me/stake-reminder', {
    method: 'PUT',
    auth: 'required',
    body: { weekly_stake_threshold: weeklyStakeThreshold },
  });
}

// Profile settings. Behind the `profile_settings` flag; the server holds the one document every client reads.

export function getProfile(signal?: AbortSignal): Promise<Profile> {
  return apiRequest<Profile>('/v1/me/profile', { auth: 'required', signal });
}

/** Sends only the fields that changed; the API leaves the others alone. */
export function updateProfile(change: ProfileUpdate): Promise<Profile> {
  return apiRequest<Profile>('/v1/me/profile', { method: 'PATCH', auth: 'required', body: change });
}

export function getProfileOptions(signal?: AbortSignal): Promise<ProfileOptions> {
  return apiRequest<ProfileOptions>('/v1/me/profile/options', { auth: 'required', signal });
}

// Quiet Mode (F11). Reading it and starting a break are behind the `quiet_mode` flag; ending a break never is.

export function getQuietMode(signal?: AbortSignal): Promise<QuietMode> {
  return apiRequest<QuietMode>('/v1/me/quiet', { auth: 'required', signal });
}

/** `true` starts the user's own break, `false` ends it. A break Plan Mode started is never ended here. */
export function setQuietMode(on: boolean): Promise<QuietMode> {
  return apiRequest<QuietMode>('/v1/me/quiet', { method: 'PUT', auth: 'required', body: { on } });
}

// Import-First Setup (F14). Behind the `onboarding` and `profile_settings` flags.

/** Suggestions from the recent tracker bets or one pasted slip. Writes nothing; the slip is not kept. */
export function proposeOnboarding(body: OnboardingProposalRequest): Promise<OnboardingProposal> {
  return apiRequest<OnboardingProposal>('/v1/me/onboarding/proposal', { auth: 'required', body });
}

/** Stores exactly the profile fields, books and teams sent, in one transaction. */
export function confirmOnboarding(body: OnboardingConfirm): Promise<OnboardingConfirmAnswer> {
  return apiRequest<OnboardingConfirmAnswer>('/v1/me/onboarding/confirm', { auth: 'required', body });
}

// Community. Behind the `community` flag; the leaderboard also needs `community_leaderboard`. Every route
// except the guidelines needs a signed-in user. Other people are identified by handle only.

const PAGE = 20;

/** The rules, as the API words them. The one source of truth: no client hard-codes them. */
export function getCommunityGuidelines(signal?: AbortSignal): Promise<CommunityGuidelines> {
  return apiGet<CommunityGuidelines>('/v1/community/guidelines', { signal });
}

/** The caller's own profile, or null when they have not created one yet (the API answers 404 `not_found`). */
export async function getMyCommunityProfile(signal?: AbortSignal): Promise<MyCommunityProfile | null> {
  try {
    return await apiRequest<MyCommunityProfile>('/v1/community/profile', { auth: 'required', signal });
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && error.code === 'not_found') return null;
    throw error;
  }
}

/** Creates the profile (201) or updates it (200). */
export function saveCommunityProfile(profile: ProfileUpsert): Promise<MyCommunityProfile> {
  return apiRequest<MyCommunityProfile>('/v1/community/profile', { method: 'PUT', auth: 'required', body: profile });
}

export function getCommunityProfile(handle: string, signal?: AbortSignal): Promise<CommunityProfile> {
  return apiRequest<CommunityProfile>(`/v1/community/profiles/${id(handle)}`, { auth: 'required', signal });
}

/** Picks newest first, by time only. `before` is the previous page's `next_before`. */
export function getCommunityFeed(scope: FeedScope, before?: string | null, signal?: AbortSignal): Promise<PickPage> {
  return apiRequest<PickPage>('/v1/community/feed', { auth: 'required', query: { scope, before, limit: PAGE }, signal });
}

export function getCommunityPicks(
  filters: { handle?: string | null; eventId?: string | null; league?: string | null; status?: PickStatus | null; before?: string | null } = {},
  signal?: AbortSignal,
): Promise<PickPage> {
  return apiRequest<PickPage>('/v1/community/picks', {
    auth: 'required',
    query: { handle: filters.handle, event_id: filters.eventId, league: filters.league, status: filters.status, before: filters.before, limit: PAGE },
    signal,
  });
}

export function getCommunityPick(pickId: string, signal?: AbortSignal): Promise<CommunityPick> {
  return apiRequest<CommunityPick>(`/v1/community/picks/${id(pickId)}`, { auth: 'required', signal });
}

/** A structured selection only. The server records the price and the time; there is no stake or rating to send. */
export function createCommunityPick(pick: PickCreate): Promise<CommunityPick> {
  return apiRequest<CommunityPick>('/v1/community/picks', { auth: 'required', body: pick });
}

/** Only the author, and only while the game is still upcoming (`409 pick_locked` afterwards). */
export function deleteCommunityPick(pickId: string): Promise<void> {
  return apiRequest<void>(`/v1/community/picks/${id(pickId)}`, { method: 'DELETE', auth: 'required' });
}

export function likeCommunityPick(pickId: string): Promise<LikeState> {
  return apiRequest<LikeState>(`/v1/community/picks/${id(pickId)}/like`, { method: 'PUT', auth: 'required' });
}

export function unlikeCommunityPick(pickId: string): Promise<LikeState> {
  return apiRequest<LikeState>(`/v1/community/picks/${id(pickId)}/like`, { method: 'DELETE', auth: 'required' });
}

export function getPickComments(pickId: string, before?: string | null, signal?: AbortSignal): Promise<CommentPage> {
  return apiRequest<CommentPage>(`/v1/community/picks/${id(pickId)}/comments`, { auth: 'required', query: { before, limit: PAGE }, signal });
}

export function createPickComment(pickId: string, body: string): Promise<PickComment> {
  return apiRequest<PickComment>(`/v1/community/picks/${id(pickId)}/comments`, { auth: 'required', body: { body } });
}

export function deletePickComment(commentId: string): Promise<void> {
  return apiRequest<void>(`/v1/community/comments/${id(commentId)}`, { method: 'DELETE', auth: 'required' });
}

export function followProfile(handle: string): Promise<FollowState> {
  return apiRequest<FollowState>(`/v1/community/follows/${id(handle)}`, { method: 'POST', auth: 'required' });
}

export function unfollowProfile(handle: string): Promise<void> {
  return apiRequest<void>(`/v1/community/follows/${id(handle)}`, { method: 'DELETE', auth: 'required' });
}

/** Removes the follow in both directions and hides each of the two from the other. The blocked person is not told. */
export function blockProfile(handle: string): Promise<BlockState> {
  return apiRequest<BlockState>(`/v1/community/blocks/${id(handle)}`, { method: 'PUT', auth: 'required' });
}

export function unblockProfile(handle: string): Promise<void> {
  return apiRequest<void>(`/v1/community/blocks/${id(handle)}`, { method: 'DELETE', auth: 'required' });
}

export async function getBlockedProfiles(signal?: AbortSignal): Promise<BlockEntry[]> {
  return (await apiRequest<{ items: BlockEntry[] }>('/v1/community/blocks', { auth: 'required', signal })).items;
}

/** `target_id` is the pick id, the comment id or, for a profile, its handle. */
export function reportCommunityContent(report: ReportCreate): Promise<Report> {
  return apiRequest<Report>('/v1/community/reports', { auth: 'required', body: report });
}

/** Behind the second flag, `community_leaderboard`. Ranked by the API; nothing is sorted or computed here. */
export function getLeaderboard(
  filters: { league?: string | null; window?: LeaderboardWindow } = {},
  signal?: AbortSignal,
): Promise<Leaderboard> {
  return apiRequest<Leaderboard>('/v1/community/leaderboard', { auth: 'required', query: { league: filters.league, window: filters.window }, signal });
}

export const FEATURE_UNAVAILABLE = "This feature isn't available right now.";

/** A route behind a feature flag that is off answers 404 `feature_disabled`. */
export function isFeatureDisabled(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && error.code === 'feature_disabled';
}

/** 401 on any call that carried the token, or 403 on log in with the right password. */
export function isAccountSuspended(error: unknown): boolean {
  return error instanceof ApiError && error.code === 'account_suspended';
}

/** One sentence for an inline error, with the web app's wording for the two cases that need their own. */
export function describeError(error: unknown, fallback: string): string {
  if (error instanceof ApiUnavailableError) return "OddVex can't reach its data service right now. Try again in a moment.";
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many attempts. Wait a minute, then try again.';
    if (isFeatureDisabled(error)) return FEATURE_UNAVAILABLE;
    return error.message || fallback;
  }
  return fallback;
}

/** Said when a bet save got no answer: the API may have stored it before the connection failed or timed out. */
export const BET_SAVE_UNCONFIRMED =
  "OddVex couldn't confirm the save, so this bet may already be in your tracker. Check the tracker before you save it again.";

/** A write that failed this way may still have been stored: no answer arrived, or a server error (5xx) did. */
export function saveMayBeStored(error: unknown): boolean {
  return error instanceof ApiUnavailableError || (error instanceof ApiError && error.status >= 500);
}

/**
 * `describeError` for a bet save. No answer, or a server error (5xx, which a proxy can send after the API has
 * stored the bet), may still mean the bet was stored, so those cases say so and point to the tracker. The bet cap
 * (409 `bet_limit_reached`) and the API's write limit (429 `rate_limited`, which says how long to wait) are shown
 * in the API's own words. Everything else, a 429 without the API's code included, is worded as `describeError`
 * words it.
 */
export function describeBetSaveError(error: unknown, fallback: string): string {
  if (saveMayBeStored(error)) return BET_SAVE_UNCONFIRMED;
  if (error instanceof ApiError) {
    const apiOwn = error.code === 'bet_limit_reached' || (error.status === 429 && error.code === 'rate_limited');
    if (apiOwn && error.message) return error.message;
  }
  return describeError(error, fallback);
}

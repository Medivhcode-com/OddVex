/**
 * Friendly names for the API's generated response models (`@oddvex/types`, built from services/api/openapi.json).
 * Type-only: nothing here reaches the bundle. Regenerate with `pnpm types:generate` when the API schema changes.
 */
import type { Schemas } from '@oddvex/types';

export type PriceT = Schemas['PriceOut'];
export type Book = Schemas['SportsbookRef'];
export type Team = Schemas['TeamRef'];
export type EventStatus = Schemas['EventSummaryOut']['status'];
export type BestSide = Schemas['BestPriceOut'] | null | undefined;
export type EventSummary = Schemas['EventSummaryOut'];
export type EventDetail = Schemas['EventDetailOut'];
export type Outcome = Schemas['OddsOutcomeOut'];
export type BookStatus = Schemas['BookOddsOut']['status'];
export type BookRow = Schemas['BookOddsOut'];
export type ConsensusOutcome = Schemas['ConsensusOutcomeOut'];
export type OddsComparison = Schemas['EventOddsOut'];
export type Meta = Schemas['MetaOut'];
export type League = Schemas['LeagueOut'];

export type User = Schemas['UserOut'];
export type AuthResponse = Schemas['TokenResponse'];
export type Plan = NonNullable<User['plan']>;
export type Flags = Schemas['FlagsOut']['flags'];
export type Entitlements = Schemas['EntitlementsOut'];
export type Message = Schemas['MessageOut'];
export type EmailVerification = Schemas['EmailVerificationOut'];
export type PasswordResetRequest = Schemas['PasswordResetRequest'];
export type PasswordResetConfirm = Schemas['PasswordResetConfirmRequest'];

export type ValueScreen = Schemas['ValueScreenOut'];
export type ValueRow = Schemas['ValueRowOut'];
export type BetAnalytics = Schemas['BetAnalyticsOut'];
export type AnalyticsRow = Schemas['AnalyticsRowOut'];

export type Bet = Schemas['BetOut'];
export type BetLeg = Schemas['BetLegOut'];
/**
 * The generator marks request fields that have a server-side default as required. They are not: the API fills
 * them in. `Defaulted` makes those optional again so request bodies match what the web app sends.
 */
type Defaulted<T, K extends keyof T> = Omit<T, K> & Partial<Pick<T, K>>;

export type BetLegIn = Defaulted<Schemas['BetLegIn'], 'odds_format'>;
export type BetCreate = Omit<Defaulted<Schemas['BetCreate'], 'bet_type' | 'odds_format'>, 'legs'> & { legs: BetLegIn[] };
export type BetUpdate = Omit<Defaulted<Schemas['BetUpdate'], 'odds_format'>, 'legs'> & { legs?: BetLegIn[] | null };
export type BetSettle = Schemas['BetSettleRequest'];
export type BetResult = NonNullable<Schemas['BetOut']['result']>;
export type LegResult = Schemas['LegResultIn']['result'];
export type BetSummary = Schemas['BetSummaryOut'];
export type AutoSettle = Schemas['AutoSettleOut'];
export type BetType = Schemas['BetOut']['bet_type'];
export type EntryOddsFormat = NonNullable<Schemas['BetLegIn']['odds_format']>;

export type WatchItem = Schemas['WatchlistItemOut'];
/** Today (F04): the cards the API built by its fixed rules, and whether this account refreshes by itself. */
export type Today = Schemas['TodayOut'];
export type TodayCard = Today['cards'][number];
export type WatchKind = WatchItem['kind'];

export type Player = Schemas['PlayerOut'];
export type PropBoardRow = Schemas['PropBoardRowOut'];
export type PropAnalysis = Schemas['PlayerPropsOut'];
export type TrendStress = Schemas['TrendStressOut'];
export type PropOffer = Schemas['PropOfferOut'];
export type GameLogEntry = Schemas['GameLogEntryOut'];
export type PropWindow = PropAnalysis['window'];
export type PropSplit = PropAnalysis['split'];

export type ConvertResult = Schemas['ConvertResponse'];
export type NoVigResult = Schemas['NoVigResponse'];
export type EvResult = Schemas['EVResponse'];
export type ClvResult = Schemas['CLVResponse'];
export type ParlayRequest = Omit<Schemas['ParlayRequest'], 'legs'> & {
  legs: Defaulted<Schemas['ParlayLegIn'], 'odds_format' | 'result'>[];
};
export type ParlayResult = Schemas['ParlayResponse'];

export type AssistantReply = Schemas['AssistantResponse'];

export type SyncProvider = Schemas['SyncProviderOut'];
export type SyncConnection = Schemas['SyncConnectionOut'];
export type SyncRun = Schemas['SyncRunOut'];
export type SyncDelete = Schemas['SyncConnectionDeleteOut'];
export type SyncInbox = Schemas['InboxOut'];
export type LeakWeek = Schemas['LeakWeekOut'];
export type LeakBreakdown = Schemas['LeakBreakdownOut'];
export type LeakBet = Schemas['LeakBetOut'];
export type SyncInboxException = Schemas['InboxExceptionOut'];
export type SyncInboxAccount = Schemas['InboxAccountOut'];
export type SyncInboxBet = Schemas['InboxBetOut'];
export type SyncInboxResolution = Schemas['InboxResolutionOut'];
export type SyncInboxResolutionPage = Schemas['InboxResolutionPageOut'];

export type AlertRule = Schemas['AlertRuleOut'];
export type AlertState = AlertRule['state'];
export type AlertKind = AlertRule['kind'];
export type AlertOutcomeKey = NonNullable<AlertRule['outcome_key']>;
/** One of the four rule shapes `POST /v1/alerts` accepts, told apart by `kind`. */
export type AlertCreate =
  | Defaulted<Schemas['PriceAtLeastAlertCreate'], 'odds_format'>
  | Schemas['LineMoveAlertCreate']
  | Schemas['GameStartAlertCreate']
  | Schemas['GameFinalAlertCreate'];
export type AlertUpdate = Schemas['AlertUpdate'];
export type AlertEvaluation = Schemas['AlertEvaluationOut'];

export type Notification = Schemas['NotificationOut'];
export type NotificationKind = Notification['kind'];
export type NotificationList = Schemas['NotificationListOut'];
export type NotificationPreferences = Schemas['NotificationPreferencesOut'];
/** A partial update: kinds left out keep their value. */
export type NotificationPreferencesUpdate = { in_app: Partial<Record<NotificationKind, boolean>> };
export type StakeReminder = Schemas['StakeReminderOut'];

// Profile settings (flag `profile_settings`, P0.4). One document per account, held by the server.
export type Profile = Schemas['ProfileSettingsOut'];
/** Only the fields the user changed: a field sent with a stale value would overwrite a newer one. */
export type ProfileUpdate = Partial<Pick<Schemas['ProfileSettingsUpdate'], 'state' | 'books_held' | 'odds_format' | 'unit_size' | 'dollar_view' | 'display_mode'>>;
/** Quiet Mode (F11): `GET` and `PUT /v1/me/quiet`. */
export type QuietMode = Schemas['QuietModeOut'];
export type ProfileOptions = Schemas['ProfileSettingsOptionsOut'];
export type ProfileState = Profile['state'];

// Community (flags `community` and `community_leaderboard`). Other people are known by handle only.
export type CommunityGuidelines = Schemas['CommunityGuidelinesOut'];
export type CommunityProfile = Schemas['ProfileOut'];
export type MyCommunityProfile = Schemas['MyProfileOut'];
export type ProfileUpsert = Schemas['ProfileUpsert'];
export type CommunityRecord = Schemas['CommunityRecordOut'];
/** Named `CommunityPick` so it does not shadow TypeScript's own `Pick`. */
export type CommunityPick = Schemas['PickOut'];
export type PickPage = Schemas['PickPageOut'];
export type PickCreate = Schemas['PickCreate'];
export type PickStatus = CommunityPick['status'];
export type PickOutcomeKey = PickCreate['outcome_key'];
export type PickComment = Schemas['CommentOut'];
export type CommentPage = Schemas['CommentPageOut'];
export type LikeState = Schemas['LikeStateOut'];
export type FollowState = Schemas['FollowStateOut'];
export type BlockState = Schemas['BlockStateOut'];
export type BlockEntry = Schemas['BlockEntryOut'];
export type ReportCreate = Schemas['ReportCreate'];
export type ReportReason = ReportCreate['reason'];
export type ReportTarget = ReportCreate['target_type'];
export type Report = Schemas['ReportOut'];
export type Leaderboard = Schemas['LeaderboardOut'];
export type LeaderboardRow = Schemas['LeaderboardRowOut'];
export type LeaderboardWindow = Leaderboard['window'];
export type FeedScope = 'following' | 'everyone';

export type Market = Schemas['EventOddsOut']['market'];
export type ScorecardIndex = Schemas['ScorecardIndexOut'];
export type ScorecardSeriesBrief = Schemas['ScorecardSeriesBriefOut'];
export type ScorecardSeries = Schemas['ScorecardSeriesOut'];
export type ScorecardSummary = Schemas['ScorecardSummaryOut'];
export type ScorecardFigure = Schemas['ScorecardFigureOut'];
export type ScorecardRecord = Schemas['ScorecardRecordOut'];
export type ScorecardRecordPage = Schemas['ScorecardRecordPageOut'];
export const MARKETS: readonly { value: Market; label: string }[] = [
  { value: 'moneyline', label: 'Moneyline' },
  { value: 'spread', label: 'Spread' },
  { value: 'total', label: 'Total' },
];

// Records pack (F05).
export type RecordsOverview = Schemas['RecordsOverviewOut'];
export type TaxYearReport = Schemas['TaxYearReportOut'];

/** Market search (F13): the answer to a phrase, and a choice's pins to send back with the same phrase. */
export type SearchResult = Schemas['SearchResultOut'];
export type SearchChoice = Schemas['SearchChoiceOut'];
export type SearchRefine = Schemas['SearchRefineOut'];
// Import-First Setup (flag `onboarding`, F14). The proposal writes nothing; the confirm stores what the user ticked.
export type OnboardingProposal = Schemas['OnboardingProposalOut'];
export type OnboardingProposalRequest = Schemas['OnboardingProposalIn'];
export type OnboardingConfirm = Schemas['OnboardingConfirmIn'];
export type OnboardingConfirmAnswer = Schemas['OnboardingConfirmOut'];
// Bet tags (F15), behind the `bet_tags` flag.
export type BetTag = Schemas['BetTagOut'];
export type BetTagList = Schemas['BetTagListOut'];
export type BetTagRule = Schemas['BetTagRuleOut'];
export type BetTagRuleCreated = Schemas['BetTagRuleCreatedOut'];
export type BetTagRuleApply = Schemas['BetTagRuleApplyOut'];
export type BetTagConditions = Schemas['Conditions'];
export type BetTagsOfBet = Schemas['BetTagsOfBetOut'];
export type TagResults = Schemas['TagResultsOut'];
export type TagResultRow = Schemas['TagResultRowOut'];

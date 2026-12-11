import {
  QUIET_BANNER,
  QUIET_END_QUESTION,
  QUIET_PAUSED_TEXT,
  QUIET_ROUTES,
  QUIET_SETTINGS_TEXT,
  quietBannerKind,
  quietEnds,
  quietGateShows,
  quietOn,
  quietPanelKind,
  quietSince,
} from '@/utils/quiet';
import { QUIET_OFF, QUIET_OWN, QUIET_PLAN } from '@/test/quiet';

const day = (iso: string) => new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'America/New_York' }).format(new Date(iso));

/**
 * The Settings sentences say what a break does, and must match P0.6's rules as built:
 * - OQ-45: game-start, final-score and other notifications that come due during a break are dropped, not sent later;
 *   price and line-move alerts are not evaluated during the break and are checked again when it ends.
 * - OQ-46: the two account emails a user asks for (confirm the address, reset the password) still arrive.
 * - OQ-49: prices are withheld from a signed-in viewer only.
 * A change to those rules must change these sentences, visibly, in review. The web app pins the same text.
 */
describe('the Quiet Mode wording', () => {
  it("states P0.6's rules on notifications, alerts and emails exactly", () => {
    expect(QUIET_SETTINGS_TEXT).toEqual([
      'Take a break from betting markets.',
      'While Quiet Mode is on and you are signed in, OddVex hides current prices, lines and opportunity screens, and sends you no alerts or other notifications.',
      'Game alerts, bet results and other notifications that come due during the break are not sent later.',
      'Price and line alerts wait, and are checked again when the break ends.',
      'Emails you ask for, such as a password reset, still arrive.',
      'Your bets, records, settings and help stay available.',
      'It stays on until you end it.',
    ]);
  });

  it('names the banner, the paused screen and the confirm step plainly', () => {
    expect(QUIET_BANNER).toBe('Quiet Mode is on. Current prices, lines and alerts are paused until you end it.');
    expect(QUIET_PAUSED_TEXT).toContain('hidden while Quiet Mode is on');
    expect(QUIET_END_QUESTION).toBe('End Quiet Mode now? Current prices, lines and alerts come back.');
  });

  it('formats the start and a plan end with the given date formatter', () => {
    expect(quietSince(QUIET_OWN.since, day)).toBe('On since Mar 14');
    expect(quietSince(null, day)).toBe('On');
    expect(quietEnds(QUIET_PLAN.until, day)).toBe('It ends Mar 18.');
    expect(quietEnds(null, day)).toBe('');
  });
});

describe('the Quiet Mode rules', () => {
  it('is paused only for a ready answer that says on', () => {
    expect(quietOn('ready', QUIET_OWN)).toBe(true);
    expect(quietOn('ready', QUIET_PLAN)).toBe(true);
    expect(quietOn('ready', QUIET_OFF)).toBe(false);
    for (const status of ['off', 'loading', 'error'] as const) expect(quietOn(status, null)).toBe(false);
  });

  it('gates a hidden screen: paused while on, the loading indicator before the first answer, the screen otherwise', () => {
    expect(quietGateShows('ready', QUIET_OWN)).toBe('paused');
    expect(quietGateShows('ready', QUIET_PLAN)).toBe('paused');
    expect(quietGateShows('loading', null)).toBe('loading');
    expect(quietGateShows('ready', QUIET_OFF)).toBe('screen');
    expect(quietGateShows('off', null)).toBe('screen');
    expect(quietGateShows('error', null)).toBe('screen');
  });

  it('picks the Settings panel', () => {
    expect(quietPanelKind('ready', null)).toBe('full');
    expect(quietPanelKind('loading', null)).toBe('loading');
    expect(quietPanelKind('error', null)).toBe('error');
    // The read failed but the profile says the user's own break runs: it can still be ended.
    expect(quietPanelKind('error', { on: true, source: 'user' })).toBe('end_only');
    expect(quietPanelKind('error', { on: true, source: 'plan' })).toBe('error');
    expect(quietPanelKind('error', { on: false, source: null })).toBe('error');
    expect(quietPanelKind('off', { on: true, source: 'user' })).toBe('end_only');
    expect(quietPanelKind('off', { on: true, source: 'plan' })).toBe('none');
    expect(quietPanelKind('off', { on: false, source: null })).toBe('none');
    expect(quietPanelKind('off', null)).toBe('none');
  });

  it('shows the banner for a break in effect, with End Quiet Mode only for the user own break', () => {
    expect(quietBannerKind('ready', QUIET_OWN)).toBe('own');
    expect(quietBannerKind('ready', { ...QUIET_PLAN, own_break: true, source: 'user' })).toBe('own');
    expect(quietBannerKind('ready', QUIET_PLAN)).toBe('plan');
    expect(quietBannerKind('ready', QUIET_OFF)).toBeNull();
    expect(quietBannerKind('loading', null)).toBeNull();
    expect(quietBannerKind('error', null)).toBeNull();
  });

  it('hides the screens about current prices, lines and opportunities, and gives every kept route a reason', () => {
    const hidden = Object.entries(QUIET_ROUTES)
      .filter(([, route]) => route.kind === 'hidden')
      .map(([key]) => key);
    expect(hidden.sort()).toEqual(
      [
        '(tabs)/(games)/index',
        '(tabs)/(games)/event/[id]',
        '(tabs)/(games)/community/index',
        '(tabs)/(props)/props',
        '(tabs)/(props)/player/[id]',
        '(tabs)/(tools)/value',
        '(tabs)/(tools)/parlay',
        '(tabs)/(tracker)/check',
        '(tabs)/(games)/search',
      ].sort(),
    );
    for (const route of Object.values(QUIET_ROUTES)) if (route.kind === 'kept') expect(route.reason.trim()).not.toBe('');
  });
});

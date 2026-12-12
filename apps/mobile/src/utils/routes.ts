import type { Href } from 'expo-router';

/**
 * Turns a web route the API sends (assistant suggestions, notification links) into the matching screen in
 * this app, or null when there is none. `/app/games/{id}` is the game (opened on its `market` when the link
 * names one), `/app/props/{id}` the prop analyzer (with its `market`), and the section roots go to their
 * tabs. The odds board on the web is the Games tab here. `/app/community/picks/{id}` and
 * `/app/community/profiles/{handle}` open the pick and the profile; those screens check the `community` flag
 * themselves, so a link that arrives while the flag is off lands on the "not available" state.
 * `/app/tracker/inbox` opens the sync inbox, which checks the `sync_inbox` flag itself.
 * `/app/tracker/leak` opens the Leak Report, which checks its two flags itself.
 * `/app/tracker/tags` opens the bet tags screen, which checks the `bet_tags` flag itself.
 * `/responsible-gambling`, the web page the assistant's support replies link to, opens Settings, whose
 * "Responsible gambling" panel carries the same helpline, crisis line and links.
 */
export function appRoute(href: string): Href | null {
  const [path, query = ''] = href.split('#')[0].split('?');
  const rawMarket = query
    .split('&')
    .map((pair) => pair.split('='))
    .find(([key]) => key === 'market')?.[1];
  const market = rawMarket ? decodeURIComponent(rawMarket) : undefined;
  const parts = path.replace(/\/+$/, '').split('/').filter(Boolean);
  if (parts.length === 1 && parts[0] === 'responsible-gambling') return '/settings';
  if (parts[0] !== 'app') return null;
  const [, section, rawId] = parts;
  const id = rawId ? decodeURIComponent(rawId) : undefined;
  if (section === undefined) return '/';
  if (section === 'games' || section === 'odds') {
    if (!id) return '/';
    return { pathname: '/event/[id]', params: market ? { id, market } : { id } };
  }
  if (section === 'props') {
    if (!id) return '/props';
    return { pathname: '/player/[id]', params: market ? { id, market } : { id } };
  }
  if (section === 'tools') return '/tools';
  if (section === 'parlay') return '/parlay';
  if (section === 'tracker') return parts[2] === 'inbox' ? '/inbox' : parts[2] === 'leak' ? '/leak-report' : parts[2] === 'records' ? '/records' : parts[2] === 'tags' ? '/tags' : '/tracker';
  if (section === 'settings') return '/settings';
  if (section === 'assistant') return '/assistant';
  if (section === 'notifications') return '/notifications';
  if (section === 'alerts') return { pathname: '/notifications', params: { tab: 'alerts' } };
  if (section === 'community') {
    const [, , kind, rawTarget] = parts;
    const target = rawTarget ? decodeURIComponent(rawTarget) : undefined;
    if (kind === undefined) return '/community';
    if (kind === 'picks' && target) return { pathname: '/community/picks/[id]', params: { id: target } };
    if (kind === 'profiles' && target) return { pathname: '/community/profiles/[handle]', params: { handle: target } };
    if (kind === 'leaderboard') return '/community/leaderboard';
    if (kind === 'guidelines') return '/community/guidelines';
    return '/community';
  }
  return null;
}

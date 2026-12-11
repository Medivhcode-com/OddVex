import { fireEvent, render, screen } from '@testing-library/react-native';
import { router } from 'expo-router';

import type { Today } from '@/api/types';
import { moreLines, TodayPanel } from '@/components/today-panel';
import type { Resource } from '@/hooks/use-resource';
import { emptyToday, liveEvent, openBet } from '@/test/fixtures';


function ready(data: Today): Resource<Today> {
  return { status: 'ready', data, error: undefined, refreshing: false, reload: jest.fn() };
}

const leagues = [{ key: 'nfl', name: 'NFL', sport: 'football', has_draw: false }] as never;

describe('TodayPanel', () => {
  beforeEach(() => jest.mocked(router.push).mockClear());

  it('renders the empty state: a heading and the plain sentence, and no card', async () => {
    await render(<TodayPanel today={ready(emptyToday)} leagues={leagues} />);
    expect(screen.getByRole('header', { name: 'Today' })).toBeOnTheScreen();
    expect(screen.getByText('Nothing needs your attention right now.')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: /^Open:/ })).toBeNull();
  });

  it('shows the cards in the order the API sent them, with what did not fit', async () => {
    const body: Today = {
      ...emptyToday,
      needs_attention: true,
      message: null,
      cards: [
        { id: `settlement:${openBet.id}`, kind: 'settlement', reason: 'ready_to_grade', title: 'Ready to settle', body: 'Every game in this bet has finished.', href: '/app/tracker', bet: openBet },
        { id: 'open_bets', kind: 'open_bets', title: 'Open bets', body: 'Bets waiting on a result.', href: '/app/tracker', count: 201, checked: 200 },
        { id: `watchlist_game:${liveEvent.id}`, kind: 'watchlist_game', reason: 'live', title: 'In progress', body: 'A game you follow is under way.', href: `/app/games/${liveEvent.id}`, event: liveEvent },
      ],
      more: { settlements: 2, watchlist: 1, alerts: 0 },
    };
    await render(<TodayPanel today={ready(body)} leagues={leagues} />);
    const titles = screen.getAllByRole('header').map((node) => node.props.children);
    expect(titles).toEqual(['Today', 'Ready to settle', 'Open bets', 'In progress']);
    expect(screen.queryByText('Nothing needs your attention right now.')).toBeNull();
    expect(screen.getByText('201 open. OddVex checked your 200 oldest open bets.')).toBeOnTheScreen();
    expect(screen.getByText('2 more in the tracker')).toBeOnTheScreen();
    expect(screen.getByText('1 more followed game')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Open: Ready to settle' }));
    expect(router.push).toHaveBeenCalledWith('/tracker');
  });

  it('says plainly when Today could not load, and can try again', async () => {
    const reload = jest.fn();
    await render(<TodayPanel today={{ status: 'error', data: undefined, error: new Error('x'), refreshing: false, reload }} leagues={leagues} />);
    expect(screen.getByText("OddVex can't reach its data service, so Today did not load.")).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Try loading Today again' }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('counts what did not fit', () => {
    expect(moreLines({ settlements: 0, watchlist: 0, alerts: 0 })).toEqual([]);
    expect(moreLines({ settlements: 1, watchlist: 2, alerts: 3 })).toEqual(['1 more in the tracker', '2 more followed games', '3 more alerts reached']);
  });
});

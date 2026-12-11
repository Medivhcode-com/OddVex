import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';

import type { SearchResult } from '@/api/types';
import { SearchButton } from '@/components/search-button';
import { SearchScreen } from '@/screens/search';
import { errorResponse, installFetch, jsonResponse } from '@/test/api';
import { WithFlags } from '@/test/flags';

const on = { market_search: true };

const playerTarget = (id: string, market: string) => ({
  kind: 'player_market' as const,
  market,
  market_label: market,
  href: `/app/props/${id}?market=${market}`,
  player: null,
  event: null,
});

const choose: SearchResult = {
  status: 'choose',
  reason: 'entity',
  explanation: 'More than one player is named Tidewell. They differ by team, league and position. Choose one.',
  recognised: [],
  unrecognised: [],
  target: null,
  truncated: false,
  choices: [
    { label: 'Evander Tidewell', detail: 'Harbor City Tides, NBA, G', start_time: null, refine: { player_id: 'plr_nba_hct_1', team_id: [], event_id: null }, target: playerTarget('plr_nba_hct_1', 'points') },
    { label: 'Tavish Tidewell', detail: 'Aldermoor Athletic, Soccer, FW, no Points market', start_time: null, refine: { player_id: 'plr_soccer_ald_1', team_id: [], event_id: null }, target: null },
  ],
};

const twoTeams: SearchResult = {
  ...choose,
  explanation: 'Lakeside is the name of more than one team. They differ by league. Choose one.',
  choices: [{ label: 'Lakeside Owls', detail: 'NBA, Lakeside', start_time: null, refine: { player_id: null, team_id: ['t_rv_hawks', 't_ls_owls'], event_id: null }, target: null }],
};

async function type(phrase: string) {
  await fireEvent.changeText(screen.getByLabelText('Search markets'), phrase);
  await fireEvent.press(screen.getByRole('button', { name: 'Search' }));
}

beforeEach(() => jest.mocked(router.push).mockClear());

describe('SearchScreen', () => {
  it('shows "not available" and asks for nothing while the flag is off', async () => {
    const { fetchMock } = installFetch();
    await render(
      <WithFlags flags={{}}>
        <SearchScreen />
      </WithFlags>,
    );
    expect(screen.getByText("This feature isn't available right now.")).toBeOnTheScreen();
    expect(screen.queryByLabelText('Search markets')).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('opens the market screen for a resolved answer', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse({ ...choose, status: 'resolved', reason: 'player_market', choices: [], target: playerTarget('plr_nba_hct_1', 'rebounds') }));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('Evander Tidewell boards');
    await waitFor(() => expect(router.push).toHaveBeenCalledWith({ pathname: '/player/[id]', params: { id: 'plr_nba_hct_1', market: 'rebounds' } }));
  });

  it('lists the choices with how they differ; a choice with a target opens it, one without asks again with its pins', async () => {
    const { fetchMock, sent } = installFetch();
    fetchMock.mockResolvedValueOnce(jsonResponse(choose)).mockResolvedValueOnce(jsonResponse(twoTeams));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('tidewell points');
    expect(await screen.findByText(choose.explanation)).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Evander Tidewell, Harbor City Tides, NBA, G' }));
    expect(router.push).toHaveBeenCalledWith({ pathname: '/player/[id]', params: { id: 'plr_nba_hct_1', market: 'points' } });

    await fireEvent.press(screen.getByRole('button', { name: 'Tavish Tidewell, Aldermoor Athletic, Soccer, FW, no Points market' }));
    await screen.findByText(twoTeams.explanation);
    expect(sent()[1]).toMatchObject({ method: 'POST', path: '/v1/search/markets', body: { q: 'tidewell points', player_id: 'plr_soccer_ald_1', team_id: [], event_id: null } });
  });

  it('sends two team pins as a list when a choice carries them', async () => {
    const { fetchMock, sent } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(twoTeams));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('Riverton Lakeside spread');
    await fireEvent.press(await screen.findByRole('button', { name: 'Lakeside Owls, NBA, Lakeside' }));
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1].body).toEqual({ q: 'Riverton Lakeside spread', player_id: null, team_id: ['t_rv_hawks', 't_ls_owls'], event_id: null });
  });

  it('clears the choices when the phrase is edited', async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValue(jsonResponse(choose));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('tidewell points');
    await screen.findByText(choose.explanation);
    await fireEvent.changeText(screen.getByLabelText('Search markets'), 'tidewell rebounds');
    expect(screen.queryByText(choose.explanation)).toBeNull();
    expect(screen.queryByRole('button', { name: /Evander Tidewell/ })).toBeNull();
  });

  it('shows the help text and the responsible-gambling link for a support answer', async () => {
    const { fetchMock } = installFetch();
    const explanation = 'The National Problem Gambling Helpline is confidential: call 1-800-MY-RESET (1-800-697-3738).';
    fetchMock.mockResolvedValue(jsonResponse({ ...choose, status: 'support', reason: 'distress', explanation, choices: [] }));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('I keep chasing my losses');
    expect(await screen.findByText(explanation)).toBeOnTheScreen();
    expect(screen.getByRole('link', { name: 'Call the National Problem Gambling Helpline, 1-800-697-3738' })).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Responsible gambling' }));
    expect(router.push).toHaveBeenCalledWith('/settings');
  });

  it("shows the API's message for a choice that is no longer available", async () => {
    const { fetchMock } = installFetch();
    fetchMock.mockResolvedValue(errorResponse(422, 'invalid_choice', 'This choice is no longer available. Search again.'));
    await render(
      <WithFlags flags={on}>
        <SearchScreen />
      </WithFlags>,
    );
    await type('tidewell points');
    expect(await screen.findByText('This choice is no longer available. Search again.')).toBeOnTheScreen();
  });
});

describe('SearchButton', () => {
  it('is not rendered while the flag is off, and opens search while it is on', async () => {
    const { unmount } = await render(
      <WithFlags flags={{}}>
        <SearchButton />
      </WithFlags>,
    );
    expect(screen.queryByRole('button', { name: 'Search markets' })).toBeNull();
    unmount();
    await render(
      <WithFlags flags={on}>
        <SearchButton />
      </WithFlags>,
    );
    await fireEvent.press(screen.getByRole('button', { name: 'Search markets' }));
    expect(router.push).toHaveBeenCalledWith('/search');
  });
});

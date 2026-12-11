import { fireEvent, render, screen } from '@testing-library/react-native';

import { TrendStressPanel } from '@/components/trend-stress';
import { trendStress } from '@/test/fixtures';

describe('TrendStressPanel', () => {
  it('renders nothing without a member', async () => {
    await render(<TrendStressPanel stress={undefined} />);
    expect(screen.queryByText('Trend stress test')).toBeNull();
  });

  it('renders nothing for a verdict it does not know', async () => {
    await render(<TrendStressPanel stress={{ ...trendStress, verdict: 'lock' as typeof trendStress.verdict }} />);
    expect(screen.queryByText('Trend stress test')).toBeNull();
  });

  it("says the API's verdict in words and opens its figures on press", async () => {
    await render(<TrendStressPanel stress={trendStress} />);
    const toggle = screen.getByRole('button', {
      name: 'Trend stress test: Fragile: dropping one game or leaving out overtime games changes this',
    });
    expect(toggle).not.toBeExpanded();
    expect(screen.queryByText(/Recent: 2 of 5 over/)).toBeNull();

    await fireEvent.press(toggle);
    expect(toggle).toBeExpanded();
    expect(screen.getByLabelText('Recent, 2 over of 5 games, 40.0%')).toBeOnTheScreen();
    expect(screen.getByLabelText('All logged games, 17 over of 40 games, 42.5%')).toBeOnTheScreen();
    expect(screen.getByLabelText('Recent without overtime games, 1 over of 4 games, 25.0%')).toBeOnTheScreen();
    expect(
      screen.getByText('Recent: 2 of 5 over (40.0%). All logged games: 17 of 40 (42.5%, 95% range 28.5% to 57.8%). 5 games are in both.'),
    ).toBeOnTheScreen();
    expect(
      screen.getByText(
        'A change counts when the recent rate moves 10 percentage points or more, or no longer sits on the same side of the rate of all logged games.',
      ),
    ).toBeOnTheScreen();
    expect(screen.getByText(/Past games only; this is not a prediction\.$/)).toBeOnTheScreen();
  });

  it('says when overtime is not reported', async () => {
    await render(
      <TrendStressPanel
        stress={{
          ...trendStress,
          verdict: 'holds_ot_unknown',
          overtime: { reported: false, unknown_games: 40, recent_games: null, baseline_games: null, recent: null, baseline: null, flag: null },
        }}
      />,
    );
    await fireEvent.press(screen.getByRole('button', { name: 'Trend stress test: No single game changes this; overtime cannot be checked' }));
    expect(screen.getByText('Overtime is not reported for 40 of these games, so this check cannot be made.')).toBeOnTheScreen();
    expect(screen.queryByLabelText(/without overtime games/)).toBeNull();
  });
});

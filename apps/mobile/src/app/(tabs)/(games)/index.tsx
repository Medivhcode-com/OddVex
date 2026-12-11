import { QuietGate } from '@/components/quiet-gate';
import { GamesScreen } from '@/screens/games';

export default function GamesRoute() {
  return (
    <QuietGate>
      <GamesScreen />
    </QuietGate>
  );
}

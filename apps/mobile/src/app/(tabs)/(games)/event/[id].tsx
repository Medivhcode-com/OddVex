import { useLocalSearchParams } from 'expo-router';

import { QuietGate } from '@/components/quiet-gate';
import { GameDetailScreen } from '@/screens/game-detail';

export default function GameDetailRoute() {
  const { id, market } = useLocalSearchParams<{ id: string; market?: string }>();
  return (
    <QuietGate>
      <GameDetailScreen eventId={id} initialMarket={market} />
    </QuietGate>
  );
}

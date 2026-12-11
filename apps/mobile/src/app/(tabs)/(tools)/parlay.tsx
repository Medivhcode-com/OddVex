import { QuietGate } from '@/components/quiet-gate';
import { ParlayScreen } from '@/screens/tools';

export default function ParlayRoute() {
  return (
    <QuietGate>
      <ParlayScreen />
    </QuietGate>
  );
}

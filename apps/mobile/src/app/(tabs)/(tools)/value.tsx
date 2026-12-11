import { QuietGate } from '@/components/quiet-gate';
import { ValueScreen } from '@/screens/value';

export default function ValueRoute() {
  return (
    <QuietGate>
      <ValueScreen />
    </QuietGate>
  );
}

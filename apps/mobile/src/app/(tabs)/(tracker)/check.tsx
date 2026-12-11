import { QuietGate } from '@/components/quiet-gate';
import { CheckSlipScreen } from '@/screens/check-slip';

export default function CheckRoute() {
  return (
    <QuietGate>
      <CheckSlipScreen />
    </QuietGate>
  );
}

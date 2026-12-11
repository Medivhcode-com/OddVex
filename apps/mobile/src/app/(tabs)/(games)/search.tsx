import { QuietGate } from '@/components/quiet-gate';
import { SearchScreen } from '@/screens/search';

export default function SearchRoute() {
  return (
    <QuietGate>
      <SearchScreen />
    </QuietGate>
  );
}

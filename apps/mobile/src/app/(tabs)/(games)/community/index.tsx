import { QuietGate } from '@/components/quiet-gate';
import { CommunityFeedScreen } from '@/screens/community-feed';

export default function CommunityRoute() {
  return (
    <QuietGate>
      <CommunityFeedScreen />
    </QuietGate>
  );
}

import type { ReactNode } from 'react';

import { QuietScreen } from '@/components/quiet-screen';
import { Screen } from '@/components/screen';
import { SkeletonCards } from '@/components/states';
import { useQuiet } from '@/providers/quiet';
import { QUIET_LOADING, quietGateShows } from '@/utils/quiet';

/**
 * Stands in front of every screen Quiet Mode hides (F11; the list is `QUIET_ROUTES`). While Quiet Mode is on it renders
 * the paused screen and the screen never mounts, so it fetches nothing. While the first read is under way it renders the
 * loading indicator, so the screen does not mount and fetch before the answer is known. Otherwise (the flag off or still
 * loading, nobody signed in, Quiet Mode off, or the read failed) it renders the screen. Its market requests carry the
 * token whenever the app holds one, at launch too (the API client waits until the saved session is read), so the API's
 * hook still withholds the market from a quiet user.
 */
export function QuietGate({ children }: { children: ReactNode }) {
  const { status, quiet } = useQuiet();
  const shows = quietGateShows(status, quiet);
  if (shows === 'paused') return <QuietScreen />;
  if (shows === 'loading') {
    return (
      <Screen banner={false}>
        <SkeletonCards label={QUIET_LOADING} count={2} />
      </Screen>
    );
  }
  return <>{children}</>;
}

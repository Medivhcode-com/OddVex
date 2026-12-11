import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * The game or player a user last opened on this device, for Today's "Pick up where you left off" card (F04).
 * One key per account (`oddvex.last-research.<user id>`), so another account signed in on the same device never
 * gets someone else's card, however the earlier session ended. Written only while the `today` flag is on, never
 * sent anywhere except as the `research` parameter of `GET /v1/me/today`, and at most about 80 bytes.
 */
export const RESEARCH_STORAGE_PREFIX = 'oddvex.last-research.';
const RESEARCH = /^(event|player):[A-Za-z0-9_.-]{1,64}$/;

export function researchKey(userId: string): string {
  return `${RESEARCH_STORAGE_PREFIX}${userId}`;
}

export async function rememberResearch(userId: string, research: string): Promise<void> {
  if (!RESEARCH.test(research)) return;
  try {
    await AsyncStorage.setItem(researchKey(userId), research);
  } catch {
    // Storage refused the write: Today simply shows no research card.
  }
}

/** The research reference this account last opened here, or null. A value this app did not write is ignored. */
export async function readResearch(userId: string): Promise<string | null> {
  try {
    const value = await AsyncStorage.getItem(researchKey(userId));
    return value !== null && RESEARCH.test(value) ? value : null;
  } catch {
    return null;
  }
}

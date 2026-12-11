import { createContext, use } from 'react';

/**
 * Dollar View (F06): whether the account's profile holds `dollar_view: true`. Provided by `ProfileProvider`; a module
 * of its own so `useResource` can read it without importing the providers that themselves load resources.
 */
export const DollarViewContext = createContext(false);

export function useDollarView(): boolean {
  return use(DollarViewContext);
}

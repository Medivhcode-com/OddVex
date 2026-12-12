/**
 * Dollar View (F06): the 18 requests that take `dollar_view` (services/api `dollar_view/scope.py`). A test keeps this
 * list equal to the operations that declare the parameter in `services/api/openapi.json`.
 */
export const DOLLAR_REQUESTS: readonly { method: string; pattern: RegExp; operation: string }[] = [
  { method: 'GET', pattern: /^\/v1\/events$/, operation: 'list_events' },
  { method: 'GET', pattern: /^\/v1\/events\/[^/]+$/, operation: 'get_event' },
  { method: 'GET', pattern: /^\/v1\/events\/[^/]+\/odds$/, operation: 'get_event_odds' },
  { method: 'GET', pattern: /^\/v1\/players\/[^/]+$/, operation: 'get_player' },
  { method: 'GET', pattern: /^\/v1\/players\/[^/]+\/props$/, operation: 'get_player_props' },
  { method: 'GET', pattern: /^\/v1\/props$/, operation: 'list_props' },
  { method: 'GET', pattern: /^\/v1\/value$/, operation: 'list_value' },
  { method: 'GET', pattern: /^\/v1\/bets$/, operation: 'list_bets' },
  { method: 'POST', pattern: /^\/v1\/bets$/, operation: 'create_bet' },
  { method: 'POST', pattern: /^\/v1\/bets\/auto-settle$/, operation: 'auto_settle_bets' },
  { method: 'GET', pattern: /^\/v1\/bets\/(?!summary$|analytics$|export-csv$)[^/]+$/, operation: 'get_bet' },
  { method: 'PATCH', pattern: /^\/v1\/bets\/[^/]+$/, operation: 'update_bet' },
  { method: 'POST', pattern: /^\/v1\/bets\/[^/]+\/settle$/, operation: 'settle_bet' },
  { method: 'POST', pattern: /^\/v1\/quant\/convert$/, operation: 'quant_convert' },
  { method: 'POST', pattern: /^\/v1\/quant\/no-vig$/, operation: 'quant_no_vig' },
  { method: 'POST', pattern: /^\/v1\/quant\/ev$/, operation: 'quant_ev' },
  { method: 'POST', pattern: /^\/v1\/quant\/parlay$/, operation: 'quant_parlay' },
  { method: 'POST', pattern: /^\/v1\/quant\/clv$/, operation: 'quant_clv' },
];

/** Whether a request is one of the 18 (the query string, if any, is ignored). */
export function isDollarRequest(method: string, path: string): boolean {
  const bare = path.split('?')[0];
  const verb = method.toUpperCase();
  return DOLLAR_REQUESTS.some((entry) => entry.method === verb && entry.pattern.test(bare));
}

/** `url` with `dollar_view=true` added to its query. */
export function withDollarView(url: string): string {
  return `${url}${url.includes('?') ? '&' : '?'}dollar_view=true`;
}

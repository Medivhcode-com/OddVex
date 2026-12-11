import { browserWantsDollarView, isDollarRequest, withDollarView } from "@/lib/dollar-view";

/** Browser-side calls go through the same-origin bridge at /api/ov. */
export class ClientApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    /** The API's `error.details`, when it sent any (for example the content rule that matched). */
    public details?: unknown,
  ) {
    super(message);
  }
}

/**
 * A browser call through the bridge. One of the 18 Dollar View requests gets `dollar_view=true` while the profile the
 * app holds says so (F06; set by the profile provider, read here at call time).
 */
export async function clientApi<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = options.method ?? (options.body === undefined ? "GET" : "POST");
  const target = browserWantsDollarView() && isDollarRequest(method, path) ? withDollarView(path) : path;
  let response: Response;
  try {
    response = await fetch(`/api/ov${target}`, {
      method,
      headers: options.body === undefined ? undefined : { "content-type": "application/json" },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ClientApiError(0, "network", "You appear to be offline. Check your connection and try again.");
  }
  if (response.status === 204) return undefined as T;
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {}
  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error;
    throw new ClientApiError(response.status, error?.code ?? "http_error", error?.message ?? `Request failed (${response.status}).`, error?.details);
  }
  return payload as T;
}

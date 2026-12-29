export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly code: string | null = null,
              readonly body: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
  }
  /** The route itself does not exist in the running backend. */
  get missingRoute() { return this.status === 404 && this.message === "Not Found"; }
}

const FALLBACK: Record<number, string> = {
  401: "Your sign-in has ended. Sign in again.",
  403: "Your role cannot do this.",
  404: "Not found, or it belongs to another prison.",
  413: "The file is too large.",
  502: "The VIGILVOICE service is not running.",
  503: "The service is unavailable. Try again.",
};

export function toError(status: number, body: unknown): ApiError {
  const data = body && typeof body === "object" ? (body as Record<string, unknown>) : {};
  let message = FALLBACK[status] ?? "The request failed. Try again.";
  // The backend always answers a 404 in JSON. Without it, something else answered.
  if (status === 404 && body === null) message = "This address does not lead to the VIGILVOICE service. Check the dashboard's address.";
  if (typeof data.detail === "string") message = data.detail;
  else if (Array.isArray(data.detail)) {
    // FastAPI's own validation errors: a list of {loc, msg}.
    const parts = data.detail.map((d: { loc?: unknown[]; msg?: string }) =>
      `${(d.loc ?? []).filter((x) => !["body", "query", "path"].includes(String(x))).join(".")}: ${d.msg ?? "not valid"}`);
    if (parts.length) message = parts.join("; ");
  }
  return new ApiError(status, message, typeof data.code === "string" ? data.code : null, data);
}

let devOfficer: string | null = null;
let onSignedOut: () => void = () => {};
/** Development sign-in only: the staff number the backend is asked to trust. */
export const setDevOfficer = (staffNo: string | null) => { devOfficer = staffNo; };
export const setSignedOutHandler = (fn: () => void) => { onSignedOut = fn; };
export const authHeaders = (): Record<string, string> => (devOfficer ? { "x-dev-officer": devOfficer } : {});
export const signedOut = () => onSignedOut();

export type Query = Record<string, string | number | boolean | null | undefined | readonly string[]>;
export function withQuery(path: string, query: Query = {}): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) value.forEach((v) => q.append(key, v));
    else if (value !== null && value !== undefined && value !== "") q.set(key, String(value));
  }
  const text = q.toString();
  return text ? `${path}?${text}` : path;
}

export async function api<T>(path: string, options: {
  method?: "GET" | "POST"; body?: unknown; query?: Query; signal?: AbortSignal; quiet401?: boolean; keepalive?: boolean;
} = {}): Promise<T> {
  const timeout = AbortSignal.timeout(20_000);
  let response: Response;
  try {
    response = await fetch(withQuery(path, options.query), {
      method: options.method ?? "GET",
      headers: { ...authHeaders(), ...(options.body === undefined ? {} : { "content-type": "application/json" }) },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal ? AbortSignal.any([options.signal, timeout]) : timeout,
      cache: "no-store",
      keepalive: options.keepalive,
    });
  } catch (e) {
    if (options.signal?.aborted) throw e;
    throw new ApiError(0, timeout.aborted ? "The service took too long to answer. Try again."
      : "Cannot reach the VIGILVOICE service. Check the connection.", "unreachable");
  }
  const text = await response.text();
  let body: unknown = null;
  try { body = text ? JSON.parse(text) : null; } catch { /* not JSON: the status decides */ }
  if (!response.ok) {
    if (response.status === 401 && !options.quiet401) onSignedOut();
    throw toError(response.status, body);
  }
  return body as T;
}
export const post = <T>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });

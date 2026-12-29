// One way to talk to the backend, for both apps.
export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly code: string | null = null) {
    super(message);
    this.name = "ApiError";
  }
}
/** The request may never have arrived, or the service may be back in a moment. */
export const temporary = (e: unknown) => e instanceof ApiError && [0, 502, 503, 504].includes(e.status);

export function toError(status: number, body: unknown): ApiError {
  const data = body && typeof body === "object" ? (body as { detail?: unknown; code?: unknown }) : {};
  const message = typeof data.detail === "string" ? data.detail : "The request failed. Try again.";
  return new ApiError(status, message, typeof data.code === "string" ? data.code : null);
}

export interface Ask {
  method?: "GET" | "POST";
  body?: unknown;
  /** Only for a request that is safe to repeat. */
  repeat?: boolean;
  headers?: Record<string, string>;
}
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

export class Http {
  constructor(private base: string, private headers: () => Record<string, string>,
              private timeoutMs = 15_000, private pauseMs = 600) {}

  async ask<T>(path: string, options: Ask = {}): Promise<T> {
    for (let left = options.repeat ? 2 : 0; ; left--) {
      try {
        return await this.once<T>(path, options);
      } catch (e) {
        if (left <= 0 || !temporary(e)) throw e;
        await wait(this.pauseMs * (3 - left));
      }
    }
  }

  private async once<T>(path: string, { method = "GET", body, headers }: Ask): Promise<T> {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), this.timeoutMs);
    try {
      const r = await fetch(this.base + path, {
        method,
        headers: { ...this.headers(), ...headers, ...(body === undefined ? {} : { "content-type": "application/json" }) },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: stop.signal,
        cache: "no-store",
      });
      const text = await r.text();
      let data: unknown = null;
      try { data = text ? JSON.parse(text) : null; } catch { /* not JSON: checked below */ }
      if (!r.ok) throw toError(r.status, data);
      if (text && data === null) throw new ApiError(502, "The answer could not be read.", "unreadable");
      return data as T;
    } catch (e) {
      if (e instanceof ApiError) throw e;
      throw new ApiError(0, "Cannot reach the service.", stop.signal.aborted ? "timeout" : "unreachable");
    } finally {
      clearTimeout(timer);
    }
  }
}

/** An answer without a field that the app relies on is an error here, not later on a screen. */
export function need<T extends object>(value: T, ...names: (keyof T & string)[]): T {
  for (const name of names)
    if (value?.[name] === undefined || value[name] === null)
      throw new ApiError(502, "The answer could not be read.", "unreadable");
  return value;
}

const API_BASE = import.meta.env.VITE_API_BASE ?? "";
const DEFAULT_TTL_MS = 30_000;

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface CacheEntry {
  data: unknown;
  expiresAt: number;
}

const responseCache = new Map<string, CacheEntry>();
const inFlight = new Map<string, Promise<unknown>>();
let cacheGeneration = 0;

function fullUrl(path: string): string {
  return `${API_BASE}${path}`;
}

/** Read a previously fetched response without triggering a request. */
export function peekJson<T>(path: string): { data: T; fresh: boolean } | null {
  const entry = responseCache.get(fullUrl(path));
  if (!entry) return null;
  return {
    data: entry.data as T,
    fresh: entry.expiresAt > Date.now(),
  };
}

/** Drop cached GET responses, optionally only keys containing a prefix. */
export function clearJsonCache(prefix?: string): void {
  cacheGeneration += 1;
  if (!prefix) {
    responseCache.clear();
    inFlight.clear();
    return;
  }
  for (const key of [...responseCache.keys()]) {
    if (key.includes(prefix)) responseCache.delete(key);
  }
  for (const key of [...inFlight.keys()]) {
    if (key.includes(prefix)) inFlight.delete(key);
  }
}

async function errorMessage(response: Response): Promise<string> {
  let detail = `${response.status} ${response.statusText}`;
  try {
    const payload = (await response.json()) as { detail?: string };
    if (payload.detail) detail = payload.detail;
  } catch {
    // Keep the status text when the body is not JSON.
  }
  return detail;
}

export async function getJson<T>(
  path: string,
  options?: { force?: boolean; ttlMs?: number; signal?: AbortSignal },
): Promise<T> {
  const url = fullUrl(path);
  const ttlMs = options?.ttlMs ?? DEFAULT_TTL_MS;
  const now = Date.now();

  if (!options?.force) {
    const entry = responseCache.get(url);
    if (entry && entry.expiresAt > now) return entry.data as T;
    const pending = inFlight.get(url);
    if (pending) return pending as Promise<T>;
  }

  const request = (async () => {
    const response = await fetch(url, {
      headers: { Accept: "application/json" },
      signal: options?.signal,
    });
    if (!response.ok) {
      throw new ApiError(await errorMessage(response), response.status);
    }
    return (await response.json()) as T;
  })();

  inFlight.set(url, request);
  const generation = cacheGeneration;
  try {
    const data = await request;
    if (generation === cacheGeneration) {
      responseCache.set(url, { data, expiresAt: Date.now() + ttlMs });
    }
    return data;
  } finally {
    if (inFlight.get(url) === request) inFlight.delete(url);
  }
}

export async function sendJson<T>(
  path: string,
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  body?: unknown,
): Promise<T> {
  const response = await fetch(fullUrl(path), {
    method,
    headers: {
      Accept: "application/json",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    throw new ApiError(await errorMessage(response), response.status);
  }
  const payload = (await response.json()) as T;
  // Any mutation can invalidate account, risk, signal, and overview data.
  clearJsonCache();
  return payload;
}

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getJson, peekJson } from "../api";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
}

interface ApiSnapshot<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

export function useApi<T>(
  path: string,
  params?: Record<string, string | number | boolean | undefined>,
  options?: { ttlMs?: number; refreshMs?: number; enabled?: boolean },
): ApiState<T> {
  const ttlMs = options?.ttlMs ?? 30_000;
  const refreshMs = options?.refreshMs;
  const enabled = options?.enabled ?? true;
  const paramKey = JSON.stringify(params ?? {});
  const query = useMemo(() => {
    if (!params) return "";
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        search.set(key, String(value));
      }
    });
    const value = search.toString();
    return value ? `?${value}` : "";
    // paramKey is the stable identity for the params object.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paramKey]);

  const url = `${path}${query}`;
  const [state, setState] = useState<ApiSnapshot<T>>(() => {
    const cached = peekJson<T>(url);
    return {
      data: cached?.data ?? null,
      error: null,
      loading: !cached,
    };
  });
  const requestId = useRef(0);
  const previousUrl = useRef(url);

  const fetchData = useCallback(
    async (force: boolean) => {
      const cached = peekJson<T>(url);
      if (cached) {
        setState({
          data: cached.data,
          error: null,
          loading: false,
        });
        if (cached.fresh && !force) return;
      }

      const id = ++requestId.current;
      setState((previous) => ({
        data: previous.data,
        error: null,
        loading: previous.data === null,
      }));

      try {
        const payload = await getJson<T>(url, { force, ttlMs });
        if (id === requestId.current) {
          setState({ data: payload, error: null, loading: false });
        }
      } catch (error) {
        if (id === requestId.current) {
          const message = error instanceof Error ? error.message : "Request failed";
          setState((previous) => ({
            data: previous.data,
            error: previous.data === null ? message : null,
            loading: false,
          }));
        }
      }
    },
    [url, ttlMs],
  );

  const reload = useCallback(async () => {
    await fetchData(true);
  }, [fetchData]);

  useEffect(() => {
    if (previousUrl.current !== url) {
      previousUrl.current = url;
      const cached = peekJson<T>(url);
      setState({
        data: cached?.data ?? null,
        error: null,
        loading: !cached,
      });
    }
    if (!enabled) {
      setState((previous) => ({ ...previous, loading: false }));
      return;
    }
    void fetchData(false);
    if (!refreshMs) return;
    const timer = window.setInterval(() => {
      void fetchData(true);
    }, refreshMs);
    return () => window.clearInterval(timer);
  }, [url, fetchData, refreshMs, enabled]);

  return { ...state, reload };
}

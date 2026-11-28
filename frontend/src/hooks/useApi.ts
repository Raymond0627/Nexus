import { useCallback, useEffect, useMemo, useState } from "react";
import { getJson } from "../api";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
}

export function useApi<T>(
  path: string,
  params?: Record<string, string | number | boolean | undefined>,
): ApiState<T> {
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

  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await getJson<T>(`${path}${query}`);
      setData(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setLoading(false);
    }
  }, [path, query]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, error, loading, reload };
}

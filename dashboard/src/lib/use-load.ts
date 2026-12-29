"use client";
import { useCallback, useEffect, useEffectEvent, useState } from "react";
import { ApiError } from "@/lib/api/client";

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, "Something went wrong. Try again."));

/** Loads when `key` changes. Reloading keeps what is on screen until the answer comes. */
export function useLoad<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<{ key: string; data: T | null; error: ApiError | null } | null>(null);
  const [tick, setTick] = useState(0);
  const run = useEffectEvent(load);
  useEffect(() => {
    if (key === null) return;
    const abort = new AbortController();
    run(abort.signal).then(
      (data) => { if (!abort.signal.aborted) setState({ key, data, error: null }); },
      (e) => { if (!abort.signal.aborted) setState((s) => ({ key, data: s?.key === key ? s.data : null, error: asError(e) })); });
    return () => abort.abort();
  }, [key, tick]);
  const mine = state !== null && state.key === key ? state : null;
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data: mine?.data ?? null, error: mine?.error ?? null, loading: key !== null && mine === null, reload };
}

export interface Page<T> { items: T[]; nextCursor: string | null }
/** A list read page by page. Reloading reads again as many pages as were open. */
export function usePages<T>(key: string | null, fetchPage: (cursor: string | null, signal?: AbortSignal) => Promise<Page<T>>) {
  const [extra, setExtra] = useState<{ key: string; pages: number }>({ key: "", pages: 1 });
  const pages = extra.key === key ? extra.pages : 1;
  const list = useLoad<Page<T>>(key, async (signal) => {
    const items: T[] = [];
    let cursor: string | null = null;
    for (let i = 0; i < pages; i++) {
      const page: Page<T> = await fetchPage(cursor, signal);
      items.push(...page.items);
      cursor = page.nextCursor;
      if (!cursor) break;
    }
    return { items, nextCursor: cursor };
  });
  const { reload } = list;
  const more = () => { if (key) { setExtra({ key, pages: pages + 1 }); reload(); } };
  return { ...list, items: list.data?.items ?? null, hasMore: Boolean(list.data?.nextCursor), more };
}

/** Runs one action at a time and keeps its refusal to show beside the button. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async (action: () => Promise<unknown>): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (e) {
      setError(asError(e));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, clear: useCallback(() => setError(null), []) };
}

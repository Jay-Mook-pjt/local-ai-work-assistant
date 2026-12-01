"use client";

import { useSyncExternalStore } from "react";

// Per-browser UI preferences (collapsed sidebar, current project) read through useSyncExternalStore, so every
// component sees the same value and other tabs follow (storage event). Private mode / blocked storage → null.
const listeners = new Map<string, Set<() => void>>();

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function subscribe(key: string) {
  return (cb: () => void) => {
    const set = listeners.get(key) ?? new Set();
    set.add(cb);
    listeners.set(key, set);
    const onStorage = (e: StorageEvent) => e.key === key && cb();
    window.addEventListener("storage", onStorage);
    return () => {
      set.delete(cb);
      window.removeEventListener("storage", onStorage);
    };
  };
}

const subscribers = new Map<string, ReturnType<typeof subscribe>>();

export function useStoredValue(key: string): string | null {
  let sub = subscribers.get(key);
  if (!sub) {
    sub = subscribe(key);
    subscribers.set(key, sub);
  }
  return useSyncExternalStore(sub, () => read(key), () => null);
}

export function writeStored(key: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* not persisted */
  }
  listeners.get(key)?.forEach((l) => l());
}

/** The login page draws its own full-screen form over the shell; the shell then loads no data (login and logout are
 *  full page loads, so checking once on mount is enough). */
export const onLoginPage = (): boolean => typeof window !== "undefined" && window.location.pathname === "/login";

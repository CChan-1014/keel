import { useEffect, useState } from "react";
import type { DialName } from "./types";

export const DIAL_ORDER: DialName[] = ["strict", "balanced", "active"];
export const DIAL_LABEL: Record<DialName, string> = { strict: "Selective", balanced: "Standard", active: "Frequent" };

export function useStored<T extends string>(key: string, initial: T, allowed: readonly T[]): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try { const v = localStorage.getItem(key) as T | null; return v && allowed.includes(v) ? v : initial; } catch { return initial; }
  });
  useEffect(() => { try { localStorage.setItem(key, value); } catch { /* storage may be blocked */ } }, [key, value]);
  return [value, setValue];
}

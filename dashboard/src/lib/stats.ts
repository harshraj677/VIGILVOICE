// Turns the backend's counts into chart rows. Nothing is counted in the browser.
import type { Tally } from "@/lib/api/types";
import { categoryShort, istDay } from "@/lib/format";

export interface Count { key: string; label: string; count: number }
/** With `order`, every name in it is kept, also at zero. Without it, the largest comes first. */
export function rowsOf(tally: Tally, label: (k: string) => string, order?: readonly string[]): Count[] {
  const keys = order ? [...order, ...Object.keys(tally).filter((k) => !order.includes(k))] : Object.keys(tally);
  const rows = keys.map((key) => ({ key, label: label(key), count: tally[key] ?? 0 }));
  return order ? rows : rows.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}
export const byCategory = (tally: Tally, l: (english: string) => string = (x) => x) => rowsOf(tally, (k) => l(categoryShort(k)));
export const daysBefore = (n: number, now = new Date()) => istDay(new Date(now.getTime() - n * 86_400_000));

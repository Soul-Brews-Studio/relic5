import { secs } from "../format";
import type { MachineFresh, MachineState } from "../types";
import type { Level } from "./HealthCard";

/** The hub judges each machine (freshness.machines[m].state, src/relic5/machines.py); the page only gives it a colour and
 *  words. Grey (away, stale, unknown) is never counted as a problem. */
const LEVEL: Record<MachineState, Level> = { mismatch: "failed", late: "warning", away: "away", stale: "unknown", unknown: "unknown", ok: "ok" };
/** A word this page does not know (an open page, a newer hub) is "unknown", not a crash. */
export const machineLevel = (f: MachineFresh): Level => LEVEL[f.state ?? "unknown"] ?? "unknown";

/** A machine's last check, "2026-10-24 07:44:42 SYNC OK  text|…": when it ran ("07:44" today, else "10-24 07:44") and what
 *  it counted. The day belongs to it: a time alone read like today's (#405). */
export function lastCheck({ sync }: MachineFresh): { at: string; counts: string } {
  const [, day, time] = sync?.match(/^(\d{4}-\d\d-\d\d) (\d\d:\d\d)/) ?? [];
  const today = new Date(Date.now() + 7 * 3600e3).toISOString().slice(0, 10);   // Bangkok, the fleet's clock (format.ts)
  return { at: !day ? "" : day === today ? time : `${day.slice(5)} ${time}`, counts: sync?.split(/SYNC (?:OK|MISMATCH)\s*/)[1] ?? "" };
}

/** The last check in a few words. */
export function syncText(f: MachineFresh): string {
  if (!f.sync) return "no chain log";
  const word = f.sync.includes("MISMATCH") ? "MISMATCH" : "SYNC";
  return f.sync_stale ? `${word} ${f.sync.slice(5, 10)}, stale` : `${word} ${lastCheck(f).at}`.trim();
}

/** The one figure on a machine's chip: how old its last push is, and why the chip is not green. */
export function machineAge({ state, push_age_s: age }: MachineFresh): string {
  const word = state === "away" ? "away" : state === "late" ? "late" : state === "mismatch" ? "MISMATCH" : "";
  if (word) return age == null ? word : `${word} ${secs(age)}`;
  return age == null ? "unknown" : secs(age) + (state === "stale" ? ", check stale" : "");
}

/** The machines that are neither in nor a problem, "1 check stale, 1 away" ("" for none). */
export function apart(machines: MachineFresh[]): string {
  const n = (state: MachineState) => machines.filter(f => f.state === state).length;
  const stale = n("stale"), unknown = n("unknown"), away = n("away");
  return [stale && `${stale} check${stale === 1 ? "" : "s"} stale`, unknown && `${unknown} unknown`, away && `${away} away`].filter(Boolean).join(", ");
}

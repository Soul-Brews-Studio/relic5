import { secs } from "../format";
import type { MachineFresh, MachineState } from "../types";
import type { Level } from "./HealthCard";

/** The hub judges each machine (freshness.machines[m].state, src/relic5/machines.py); the page only gives it a colour and
 *  words. Grey (away, stale, unknown) is never counted as a problem. */
const LEVEL: Record<MachineState, Level> = { mismatch: "failed", late: "warning", away: "away", stale: "unknown", unknown: "unknown", ok: "ok" };
export const machineLevel = (f: MachineFresh): Level => LEVEL[f.state ?? "unknown"];

/** A machine's last check, "2026-10-24 07:44:42 SYNC OK  text|…", in a few words. An old MISMATCH says its day, because the
 *  time alone read like today's (#405). */
export function syncText({ sync, sync_stale }: MachineFresh): string {
  if (!sync) return "no chain log";
  return !sync.includes("MISMATCH") ? `SYNC ${sync.slice(11, 16)}` : sync_stale ? `MISMATCH ${sync.slice(5, 10)}, stale` : `MISMATCH ${sync.slice(11, 16)}`;
}

/** The one figure on a machine's chip: how old its last push is, and why it is grey. */
export function machineAge({ state, push_age_s: age }: MachineFresh): string {
  if (state === "away") return age == null ? "away" : `away ${secs(age)}`;
  return age == null ? "unknown" : secs(age) + (state === "stale" ? ", check stale" : "");
}

// relic5 in Oracle Desk. It knows only what the tool "set" brought (feed.py), and says so when that was never.
import { J, K, read } from "./json"
export function alloc(n: i32): usize { return heap.alloc(n) }
export function call(p: usize, n: i32): u64 {
  const b = String.UTF8.encode(answer(read(String.UTF8.decodeUnsafe(p, n))).text())
  return (u64(changetype<usize>(b)) << 32) | b.byteLength
}

const DAY: f64 = 86400, OLD_BACKUP: f64 = 3 * DAY

// 1664458 -> "1.66 M", 48210 -> "48,210": a number that fits a tile
function short(n: f64): string {
  if (n >= 1e6) { const h = <i32>Math.floor(n / 1e4); return (h / 100).toString() + "." + (h % 100).toString().padStart(2, "0") + " M" }
  return commas(n)
}
function commas(n: f64): string {
  const s = (<i64>n).toString(); let o = ""
  for (let i = 0; i < s.length; i++) { if (i && (s.length - i) % 3 == 0) o += ","; o += s.charAt(i) }
  return o
}
function clean(s: string, most: i32): string { return s.length > most ? s.substr(0, most) : s }
function hour(q: J, back: i32): string { return (<i32>((Math.floor((q.at("now").n + q.at("zone").n * 60) / 3600) - back) % 24)).toString().padStart(2, "0") + ":00" }

function set(q: J): J {
  const x = q.at("input"), old = q.at("store"), m = x.at("messages").n, list = x.at("machines").all, day = q.at("day").s
  if (x.at("searches").all.length > 24) return J.obj().put("no", "searches: 24 at most, the hour of now last")
  const machines: J[] = []
  for (let i = 0; i < list.length && i < 20; i++) {
    const name = clean(list[i].at("name").s, 40)
    if (name != "") machines.push(J.obj().put("name", name).set("sent", J.num(list[i].at("sent").n)))
  }
  // what the day began with: the first number of a day is measured against the last one of the day before
  let from = m
  if (old.k == K.Obj) from = old.at("day").s == day ? old.at("from").n : old.at("messages").n
  if (from > m) from = m
  const s = J.obj().set("messages", J.num(m)).set("from", J.num(from)).put("day", day).set("sessions", J.num(x.at("sessions").n)).set("searches", J.list(x.at("searches").all))
    .set("machines", J.list(machines)).set("backup", J.num(x.at("backup").n)).set("waiting", J.num(x.at("waiting").n)).put("version", clean(x.at("version").s, 40)).set("at", q.at("now"))
  const more = m - (old.k == K.Obj ? old.at("messages").n : m)
  const r = J.obj().set("out", J.obj().set("messages", J.num(m)).set("today", J.num(m - from))).set("store", s)
  return more > 0 ? r.put("say", "+" + commas(more)) : r
}

function answer(q: J): J {
  const call = q.at("call").s, s = q.at("store"), th = q.at("lang").s == "th"
  if (call == "tool") return set(q)
  if (call == "press") return J.obj()
  if (s.k != K.Obj) return J.obj().set("view", J.obj().set("parts", J.list([text(th ? "ยังไม่มีข้อมูลจาก hub" : "Nothing from the hub yet", "title"),
    text(th ? "ให้ AI รัน feed.py ของแอปนี้หนึ่งครั้ง" : "Let an agent run this app's feed.py once", "small")])))
  return q.at("place").s == "page" ? page(q, s, th) : tile(q, s, th)
}

function tile(q: J, s: J, th: bool): J {
  const today = s.at("day").s == q.at("day").s ? s.at("messages").n - s.at("from").n : 0
  const big = J.obj().put("part", "big").put("value", short(s.at("messages").n)).put("about", th ? "ข้อความที่จำไว้" : "messages kept")
  if (today > 0) big.put("change", "+" + commas(today) + (th ? " วันนี้" : " today")).set("good", J.bool(true))
  const parts = [big, chart(q, s, th)], rows: J[] = []
  const b = backup(q, s, th); if (b.at("ink").s == "needs") rows.push(b)
  const last = newest(s); if (last.k == K.Obj) rows.push(J.obj().put("title", last.at("name").s).put("sub", th ? "ส่งล่าสุด" : "sent last").set("since", last.at("sent")).put("icon", "arrow.up.circle"))
  if (rows.length) parts.push(J.obj().put("part", "rows").set("all", J.list(rows)))
  return J.obj().set("view", J.obj().set("parts", J.list(parts)))
}

function page(q: J, s: J, th: bool): J {
  const all = s.at("machines").all, lines: J[] = []
  let sum: f64 = 0; const n = s.at("searches").all; for (let i = 0; i < n.length; i++) sum += n[i].n
  for (let i = 0; i < all.length; i++) lines.push(J.obj().set("cells", J.list([J.str(all[i].at("name").s), all[i].at("sent").n > 0 ? J.obj().set("since", all[i].at("sent")) : J.str(th ? "ไม่เคย" : "never")])).put("icon", "desktopcomputer"))
  const parts = [J.obj().put("part", "section").put("title", th ? "การค้น 24 ชั่วโมง" : "Searches, 24 hours").set("count", J.num(sum)), chart(q, s, th)]
  if (lines.length) {
    parts.push(J.obj().put("part", "section").put("title", th ? "เครื่อง" : "Machines").set("count", J.num(lines.length)))
    parts.push(J.obj().put("part", "table").set("columns", J.list([J.str(th ? "เครื่อง" : "Machine"), J.str(th ? "ส่งล่าสุด" : "Sent last")])).set("all", J.list(lines)))
  }
  parts.push(J.obj().put("part", "section").put("title", "Hub"))
  const rows = [backup(q, s, th)], w = s.at("waiting").n
  rows.push(J.obj().put("title", th ? "รอทำดัชนีความหมาย" : "Waiting for search by meaning").put("value", commas(w)).put("icon", "sparkles"))
  if (s.at("version").s != "") rows.push(J.obj().put("title", th ? "รุ่น" : "Version").put("sub", s.at("version").s).put("icon", "tag"))
  parts.push(J.obj().put("part", "rows").set("all", J.list(rows)))
  const head = J.obj().put("value", short(s.at("messages").n)).put("about", th ? "ข้อความที่จำไว้" : "messages kept")
  if (s.at("sessions").n > 0) head.put("sub", commas(s.at("sessions").n) + (th ? " บทสนทนา" : " sessions"))
  return J.obj().set("view", J.obj().set("head", head).set("parts", J.list(parts)))
}

function chart(q: J, s: J, th: bool): J {
  const n = s.at("searches").all, all: J[] = []
  // the last bar is the hour of the feed, not the hour of now
  const late = <i32>(Math.floor(q.at("now").n / 3600) - Math.floor(s.at("at").n / 3600))
  for (let i = 0; i < n.length; i++) all.push(J.obj().set("value", J.num(n[i].n)).put("about", hour(q, late + n.length - 1 - i)))
  if (!all.length) return text(th ? "ยังไม่มีการค้น" : "No searches yet", "small")
  return J.obj().put("part", "chart").put("look", "bars").set("all", J.list(all)).put("ink", "accent")
}
function backup(q: J, s: J, th: bool): J {
  const t = s.at("backup").n, r = J.obj().put("title", th ? "สำรองข้อมูล" : "Backup").put("icon", "externaldrive")
  if (t <= 0) return r.put("sub", th ? "ไม่เคยทำ" : "never made").put("ink", "needs")
  r.set("since", J.num(t)); return q.at("now").n - t > OLD_BACKUP ? r.put("ink", "needs") : r
}
function newest(s: J): J {
  const all = s.at("machines").all; let best = new J()
  for (let i = 0; i < all.length; i++) if (all[i].at("sent").n > (best.k == K.Obj ? best.at("sent").n : 0)) best = all[i]
  return best
}
function text(words: string, look: string): J { return J.obj().put("part", "text").put("look", look).put("text", words) }

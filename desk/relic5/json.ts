// A small JSON reader and writer for AssemblyScript. `desk plugin new` puts it beside the plugin; it is yours to change.
// read(text) gives a J. j.k: K.Null, K.Bool, K.Num, K.Str, K.List or K.Obj; j.b, j.n, j.s: its value; j.all: what is in a list
// or an object; j.at("name"): a field, Null when it is not there. J.obj().put("words", "x").set("field", J.num(2)); J.list([…]);
// J.str("x"), J.bool(true); new J() is null; j.text() is the JSON
export enum K { Null, Bool, Num, Str, List, Obj }
export class J {
  k: K = K.Null; b: bool = false; n: f64 = 0; s: string = ""; names: string[] = []; all: J[] = [];
  static str(s: string): J { const j = new J(); j.k = K.Str; j.s = s; return j }
  static num(n: f64): J { const j = new J(); j.k = K.Num; j.n = n; return j }
  static bool(b: bool): J { const j = new J(); j.k = K.Bool; j.b = b; return j }
  static list(a: J[] = []): J { const j = new J(); j.k = K.List; j.all = a; return j }
  static obj(): J { const j = new J(); j.k = K.Obj; return j }
  /// the value of a name; Null when it is not there
  at(name: string): J { const i = this.names.indexOf(name); return i < 0 ? new J() : this.all[i] }
  set(name: string, v: J): J { const i = this.names.indexOf(name); if (i < 0) { this.names.push(name); this.all.push(v) } else this.all[i] = v; return this }
  put(name: string, s: string): J { return this.set(name, J.str(s)) }
  text(): string {
    if (this.k == K.Null) return "null"
    if (this.k == K.Bool) return this.b ? "true" : "false"
    if (this.k == K.Num) return this.n == Math.trunc(this.n) && Math.abs(this.n) < 9e15 ? (<i64>this.n).toString() : this.n.toString()
    if (this.k == K.Str) return quote(this.s)
    let o = this.k == K.List ? "[" : "{"
    for (let i = 0; i < this.all.length; i++) { if (i) o += ","; if (this.k == K.Obj) o += quote(this.names[i]) + ":"; o += this.all[i].text() }
    return o + (this.k == K.List ? "]" : "}")
  }
}
function quote(s: string): string {
  const o: string[] = []; let from = 0
  for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); if (c != 34 && c != 92 && c > 31) continue; o.push(s.substring(from, i)); from = i + 1; o.push(c == 34 ? '\\"' : c == 92 ? "\\\\" : c == 10 ? "\\n" : " ") }
  o.push(s.substring(from)); return '"' + o.join("") + '"'
}
let t = "", i = 0
function skip(): void { while (i < t.length && t.charCodeAt(i) <= 32) i++ }
function word(): string {
  // (a piece at a time, and not a letter: nothing is given back in here, so each new string costs all that came before it)
  const o: string[] = []; i++; let from = i
  while (i < t.length && t.charCodeAt(i) != 34) {
    let c = t.charCodeAt(i++)
    if (c == 92) { o.push(t.substring(from, i - 1)); c = t.charCodeAt(i++); if (c == 117) { c = <i32>parseInt(t.substr(i, 4), 16); i += 4 } else c = c == 110 ? 10 : c == 116 ? 9 : c == 114 ? 13 : c == 98 ? 8 : c == 102 ? 12 : c; o.push(String.fromCharCode(c)); from = i }
  }
  o.push(t.substring(from, i++)); return o.join("")
}
function value(): J {
  skip(); const c = t.charCodeAt(i), j = new J()
  if (c == 34) return J.str(word())
  if (c == 123 || c == 91) {
    j.k = c == 123 ? K.Obj : K.List; i++; skip()
    while (i < t.length && t.charCodeAt(i) != c + 2) { if (c == 123) { skip(); j.names.push(word()); skip(); i++ } j.all.push(value()); skip(); if (t.charCodeAt(i) == 44) { i++; skip() } }
    i++; return j
  }
  const a = i; while (i < t.length && ",]} \n\t\r".indexOf(t.charAt(i)) < 0) i++
  const w = t.substring(a, i)
  if (w == "true" || w == "false") { j.k = K.Bool; j.b = w == "true" } else if (w != "null") return J.num(parseFloat(w))
  return j
}
export function read(s: string): J { t = s; i = 0; return value() }

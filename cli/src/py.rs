//! The Python CLI's text rules, so the Rust client prints the same characters: json.dumps(indent=1,
//! ensure_ascii=False), str() of a JSON value, str.split()/rstrip() whitespace, slicing and padding by code point,
//! the `{n:,}` thousands separator and urllib's urlencode (quote_plus).
use serde_json::Value;

/// json.dumps(v, ensure_ascii=False, indent=1)
pub fn dumps(v: &Value) -> String {
    let mut out = Vec::new();
    let fmt = serde_json::ser::PrettyFormatter::with_indent(b" ");
    let mut ser = serde_json::Serializer::with_formatter(&mut out, fmt);
    serde::Serialize::serialize(v, &mut ser).expect("serialize");
    String::from_utf8(out).expect("utf8")
}

/// Python's str.isspace(): Unicode White_Space plus the four ASCII separators \x1c-\x1f
pub fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// " ".join(s.split())
pub fn squash(s: &str) -> String {
    s.split(is_space).filter(|w| !w.is_empty()).collect::<Vec<_>>().join(" ")
}

/// s.rstrip()
pub fn rstrip(s: &str) -> &str {
    s.trim_end_matches(is_space)
}

/// s[:n]
pub fn head(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

/// s[a:b] by code point
pub fn mid(s: &str, a: usize, b: usize) -> String {
    s.chars().skip(a).take(b.saturating_sub(a)).collect()
}

/// f"{s:<n}"
pub fn ljust(s: &str, n: usize) -> String {
    let len = s.chars().count();
    if len >= n { s.to_string() } else { format!("{s}{}", " ".repeat(n - len)) }
}

/// f"{n:,}" for an integer (a JSON number as the hub wrote it)
pub fn commas(v: &Value) -> String {
    let t = num_text(v);
    let (sign, digits) = t.strip_prefix('-').map(|d| ("-", d)).unwrap_or(("", t.as_str()));
    let (int, frac) = digits.split_once('.').map(|(i, f)| (i, Some(f))).unwrap_or((digits, None));
    if !int.chars().all(|c| c.is_ascii_digit()) {
        return t.clone();
    }
    let mut g = String::new();
    for (i, c) in int.chars().enumerate() {
        if i > 0 && (int.len() - i) % 3 == 0 {
            g.push(',');
        }
        g.push(c);
    }
    match frac {
        Some(f) => format!("{sign}{g}.{f}"),
        None => format!("{sign}{g}"),
    }
}

fn num_text(v: &Value) -> String {
    match v {
        Value::Number(n) => n.to_string(),
        other => s(other),
    }
}

/// str(x) inside an f-string: None, True/False, numbers as written, strings raw, containers as Python repr
pub fn s(v: &Value) -> String {
    match v {
        Value::String(x) => x.clone(),
        other => repr(other),
    }
}

/// repr(x)
pub fn repr(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => n.to_string(),
        Value::String(x) => {
            // Python picks single quotes unless the text holds a ' and no "
            let q = if x.contains('\'') && !x.contains('"') { '"' } else { '\'' };
            let mut o = String::from(q);
            for c in x.chars() {
                match c {
                    '\\' => o.push_str("\\\\"),
                    '\n' => o.push_str("\\n"),
                    '\r' => o.push_str("\\r"),
                    '\t' => o.push_str("\\t"),
                    c if c == q => {
                        o.push('\\');
                        o.push(c)
                    }
                    c if (c as u32) < 0x20 || c as u32 == 0x7f => o.push_str(&format!("\\x{:02x}", c as u32)),
                    c => o.push(c),
                }
            }
            o.push(q);
            o
        }
        Value::Array(a) => format!("[{}]", a.iter().map(repr).collect::<Vec<_>>().join(", ")),
        Value::Object(m) => format!("{{{}}}", m.iter().map(|(k, v)| format!("{}: {}", repr(&Value::String(k.clone())), repr(v))).collect::<Vec<_>>().join(", ")),
    }
}

/// Python truthiness of a JSON value
pub fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(true),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(m)) => !m.is_empty(),
    }
}

/// `a or b`: the first truthy value's str(), else str(b)
pub fn or(a: Option<&Value>, b: &str) -> String {
    if truthy(a) { s(a.unwrap()) } else { b.to_string() }
}

/// urllib.parse.urlencode(pairs): quote_plus on keys and values
pub fn urlencode(pairs: &[(String, String)]) -> String {
    pairs.iter().map(|(k, v)| format!("{}={}", quote_plus(k), quote_plus(v))).collect::<Vec<_>>().join("&")
}

fn quote_plus(s: &str) -> String {
    let mut o = String::new();
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'_' | b'.' | b'-' | b'~' => o.push(b as char),
            b' ' => o.push('+'),
            _ => o.push_str(&format!("%{b:02X}")),
        }
    }
    o
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn dumps_like_python() {
        let v: Value = serde_json::from_str(r#"{"a": [], "b": {}, "c": [1, 2.50, "ไทย\n"], "d": null}"#).unwrap();
        assert_eq!(dumps(&v), "{\n \"a\": [],\n \"b\": {},\n \"c\": [\n  1,\n  2.50,\n  \"ไทย\\n\"\n ],\n \"d\": null\n}");
    }
    #[test]
    fn commas_like_python() {
        assert_eq!(commas(&json!(1234567)), "1,234,567");
        assert_eq!(commas(&json!(-1000)), "-1,000");
        assert_eq!(commas(&json!(12)), "12");
    }
    #[test]
    fn a_time_as_the_hub_writes_it() {
        assert_eq!(utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(utc(1_797_552_000 + 3_723), "2026-12-18T01:02:03Z");
        assert_eq!(utc(1_709_208_000), "2024-02-29T12:00:00Z");
    }
    #[test]
    fn text_rules() {
        assert_eq!(squash("  a\n\tb\u{1f}c  "), "a b c");
        assert_eq!(head("ไทยabc", 2), "ไท");
        assert_eq!(ljust("ab", 4), "ab  ");
        assert_eq!(repr(&json!(["it's", null, true])), "[\"it's\", None, True]");
        assert_eq!(urlencode(&[("q".into(), "a b/ä".into())]), "q=a+b%2F%C3%A4");
    }
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { yoe + era * 400 + 1 } else { yoe + era * 400 }, m, d)
}

/// Seconds since 1970 as the hub writes a time: 2026-12-25T15:00:00Z
pub fn utc(t: i64) -> String {
    let ((y, m, d), s) = (civil_from_days(t.div_euclid(86_400)), t.rem_euclid(86_400));
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", s / 3600, s / 60 % 60, s % 60)
}

/// cli.py _th: a UTC ISO time on the fleet's clock, 'YYYY-MM-DDTHH:MM' in Bangkok (+07) (#325). An offset other than Z
/// is honoured; text that is not a time comes back as its first 16 characters.
pub fn th(ts: &str) -> String {
    let num = |a: usize, b: usize| ts.get(a..b).filter(|x| x.bytes().all(|c| c.is_ascii_digit())).and_then(|x| x.parse::<i64>().ok());
    if ts.is_empty() {
        return String::new();
    }
    let b = ts.as_bytes();
    let parsed = (|| {
        if b.len() < 16 || b[4] != b'-' || b[7] != b'-' || b[10] != b'T' || b[13] != b':' {
            return None;
        }
        let (y, mo, d, h, mi) = (num(0, 4)?, num(5, 7)?, num(8, 10)?, num(11, 13)?, num(14, 16)?);
        let tail = ts.trim_end();
        let off = if tail.ends_with('Z') {
            0
        } else if tail.len() >= 22 && matches!(&tail[tail.len() - 6..tail.len() - 5], "+" | "-") && &tail[tail.len() - 3..tail.len() - 2] == ":" {
            let sign = if &tail[tail.len() - 6..tail.len() - 5] == "-" { -1 } else { 1 };
            let n = tail.len();
            sign * (tail.get(n - 5..n - 3)?.parse::<i64>().ok()? * 60 + tail.get(n - 2..n)?.parse::<i64>().ok()?)
        } else {
            0
        };
        let mins = days_from_civil(y, mo, d) * 1440 + h * 60 + mi - off + 7 * 60;
        let (yy, mm, dd) = civil_from_days(mins.div_euclid(1440));
        let r = mins.rem_euclid(1440);
        Some(format!("{yy:04}-{mm:02}-{dd:02}T{:02}:{:02}", r / 60, r % 60))
    })();
    parsed.unwrap_or_else(|| head(ts, 16))
}

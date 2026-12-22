//! search.py's snippet_marks() (#354), for the rs engine (native.rs): the snippet around the best hit and the
//! [start, end) offsets (code points) of every query term inside it. Kept apart from native.rs so its tests run in
//! every build, also where the native engine cannot be compiled.
#![cfg_attr(not(feature = "native"), allow(dead_code))]
use std::collections::{BTreeSet, HashMap};

/// A snippet shows about 40 characters before the anchor hit and 80 after it (search.py BEFORE, AFTER)
pub const BEFORE: usize = 40;
pub const AFTER: usize = 80;

/// search.py _fold(): lower case one character at a time, so every offset stays where it was
fn fold(text: &str) -> Vec<char> {
    text.chars()
        .map(|c| {
            let mut l = c.to_lowercase();
            match (l.next(), l.next()) {
                (Some(x), None) => x,
                _ => c,
            }
        })
        .collect()
}

/// search.py _WORDCH: the characters of a Latin or number term
fn wordch(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_' || ('\u{c0}'..='\u{24f}').contains(&c)
}

/// Python's str.isspace() for one character: Unicode white space, and the four separators U+001C..U+001F
fn py_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// search.py _term_hits(): (start, end, term) of every occurrence of any term, in order. A Latin or number term
/// matches a whole word only; other terms (Thai) match inside text.
fn term_hits(folded: &[char], words: &[String]) -> Vec<(usize, usize, Vec<char>)> {
    let terms: BTreeSet<Vec<char>> = words.iter().map(|w| fold(w.trim_matches('"'))).filter(|t| !t.is_empty()).collect();
    let mut hits = Vec::new();
    for t in terms {
        let wordy = t.iter().all(|c| wordch(*c));
        let (n, k) = (folded.len(), t.len());
        let mut i = 0;
        while i + k <= n {
            let whole = !wordy || ((i == 0 || !wordch(folded[i - 1])) && (i + k == n || !wordch(folded[i + k])));
            if whole && folded[i..i + k] == t[..] {
                hits.push((i, i + k, t.clone()));
                i += k;
            } else {
                i += 1;
            }
        }
    }
    hits.sort();
    hits
}

/// search.py _anchor(): the hit whose window holds the most distinct terms, then the longer terms, then the earliest
fn anchor(hits: &[(usize, usize, Vec<char>)], before: usize, after: usize) -> Option<usize> {
    let mut count: HashMap<&[char], usize> = HashMap::new();
    let (mut lo, mut hi) = (0, 0);
    let mut best: Option<(usize, usize, i64)> = None;
    let mut at = hits.first()?.0;
    for (pos, _, _) in hits {
        while hi < hits.len() && hits[hi].0 < pos + after {
            *count.entry(&hits[hi].2[..]).or_insert(0) += 1;
            hi += 1;
        }
        while (hits[lo].0 as i64) < *pos as i64 - before as i64 {
            let t = &hits[lo].2[..];
            if let Some(c) = count.get_mut(t) {
                *c -= 1;
                if *c == 0 {
                    count.remove(t);
                }
            }
            lo += 1;
        }
        let key = (count.len(), count.keys().map(|t| t.len()).sum::<usize>(), -(*pos as i64));
        if best.is_none_or(|b| key > b) {
            best = Some(key);
            at = *pos;
        }
    }
    Some(at)
}

/// search.py snippet_marks(text, words): (snippet, marks). Terms are found in the whole text, then cut to the window;
/// white space runs become one space and the marks are offsets into the returned string.
pub fn snippet_marks(text: &str, words: &[String]) -> (String, Vec<[usize; 2]>) {
    let chars: Vec<char> = text.chars().collect();
    let hits = term_hits(&fold(text), words);
    let at = anchor(&hits, BEFORE, AFTER);
    let s = at.map_or(0, |a| a.saturating_sub(BEFORE));
    let e = at.map_or(BEFORE + AFTER, |a| a + AFTER);
    let window = &chars[s.min(chars.len())..e.min(chars.len())];
    let mut flat: Vec<char> = Vec::new();
    let mut new = vec![0usize; e - s + 1];   // window offset -> offset in the collapsed snippet
    let mut gap = true;   // nothing written yet, or the last character was a space
    for (i, c) in window.iter().enumerate() {
        new[i] = flat.len();
        if py_space(*c) {
            if !gap {
                flat.push(' ');
            }
            gap = true;
        } else {
            flat.push(*c);
            gap = false;
        }
    }
    if flat.last() == Some(&' ') {
        flat.pop();
    }
    new[window.len()] = flat.len();
    let pre = usize::from(s > 0);
    let mut spans: Vec<[usize; 2]> = Vec::new();
    for (a, b, _) in &hits {
        if *a >= s && *b <= e && *a < e {
            let (x, y) = (new[a - s], new[b - 1 - s] + 1);
            match spans.last_mut() {
                Some(last) if x <= last[1] => last[1] = last[1].max(y),
                _ => spans.push([x, y]),
            }
        }
    }
    let mut out = String::new();
    if s > 0 {
        out.push('…');
    }
    out.extend(flat);
    if e < chars.len() {
        out.push('…');
    }
    (out, spans.into_iter().map(|[a, b]| [a + pre, b + pre]).collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    /// The cases and Python's answers (tests/test_snippet_port.py keeps the file true to search.py)
    #[test]
    fn the_same_as_python_on_the_shared_cases() {
        let cases: Vec<Value> = serde_json::from_str(include_str!("../testdata/snippet_marks.json")).unwrap();
        assert!(cases.len() > 400);
        for c in &cases {
            let text = c["text"].as_str().unwrap();
            let words: Vec<String> = c["words"].as_array().unwrap().iter().map(|w| w.as_str().unwrap().to_string()).collect();
            let want: Vec<[usize; 2]> =
                c["marks"].as_array().unwrap().iter().map(|m| [m[0].as_u64().unwrap() as usize, m[1].as_u64().unwrap() as usize]).collect();
            let (snip, marks) = snippet_marks(text, &words);
            assert_eq!((snip.as_str(), &marks), (c["snippet"].as_str().unwrap(), &want), "text {text:?} words {words:?}");
        }
    }
}

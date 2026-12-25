//! Desktop, Documents and Downloads: macOS lets a program into these only after a person has said yes. The first one of an app
//! that opens such a folder waits until somebody has answered a question on the screen. relic-scan looks for sessions in the whole
//! home, so an import that nobody watched (the hub's call, an app, an agent) stood still there, for as long as nobody came (#490).

#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
const FOLDERS: [&str; 3] = ["Desktop", "Documents", "Downloads"];

/// The ones macOS would have to ask about now. It says so without a question, and nothing is opened. One that a person has
/// refused is not among them: opening it fails at once. RELIC5_GUARDED=Documents,… names them instead (the tests; empty: none).
pub fn unasked() -> Vec<String> {
    if let Ok(named) = std::env::var("RELIC5_GUARDED") {
        return named.split(',').filter(|f| !f.is_empty()).map(String::from).collect();
    }
    #[cfg(target_os = "macos")]
    if tcc::may("AllFiles") != Some(tcc::YES) {
        return FOLDERS.iter().filter(|f| tcc::may(&format!("{f}Folder")) == Some(tcc::NOBODY_WAS_ASKED)).map(|f| f.to_string()).collect();
    }
    vec![]
}

/// For relic-scan's `--exclude`: the paths of those that are there, and every folder of the home that goes with them. It leaves
/// out each path that holds the text, so "Documents (old)" goes with "Documents", and a person has to be told.
pub fn leave_out(home: &str, unasked: &[String]) -> (Vec<String>, Vec<String>) {
    let mut there: Vec<String> = std::fs::read_dir(home).into_iter().flatten().flatten()
        .filter(|e| e.file_type().is_ok_and(|t| t.is_dir()))
        .filter_map(|e| e.file_name().into_string().ok())
        .collect();
    there.sort();
    let texts: Vec<&String> = unasked.iter().filter(|f| there.contains(f)).collect();
    let with_them = there.iter().filter(|n| texts.iter().any(|t| n.starts_with(t.as_str()))).map(|n| format!("~/{n}")).collect();
    (texts.iter().map(|f| format!("{home}/{f}")).collect(), with_them)
}

#[cfg(target_os = "macos")]
mod tcc {
    use std::ffi::{CString, c_char, c_int, c_void};

    pub const YES: c_int = 0;                // 1: no
    pub const NOBODY_WAS_ASKED: c_int = 2;

    #[link(name = "CoreFoundation", kind = "framework")]
    unsafe extern "C" {
        fn CFStringCreateWithCString(allocator: *const c_void, text: *const c_char, encoding: u32) -> *const c_void;
        fn CFRelease(what: *const c_void);
    }

    /// May the app this program belongs to read what this kTCCServiceSystemPolicy… stands for? No header has the function, so
    /// it is looked up; a macOS without it gives None, and relic-scan goes in as it always did.
    pub fn may(what: &str) -> Option<c_int> {
        let service = CString::new(format!("kTCCServiceSystemPolicy{what}")).ok()?;
        unsafe {
            let lib = libc::dlopen(c"/System/Library/PrivateFrameworks/TCC.framework/TCC".as_ptr(), libc::RTLD_LAZY);
            let f = if lib.is_null() { lib } else { libc::dlsym(lib, c"TCCAccessPreflight".as_ptr()) };
            if f.is_null() {
                return None;
            }
            let preflight = std::mem::transmute::<*mut c_void, extern "C" fn(*const c_void, *const c_void) -> c_int>(f);
            let service = CFStringCreateWithCString(std::ptr::null(), service.as_ptr(), 0x0800_0100);   // UTF-8
            if service.is_null() {
                return None;
            }
            let r = preflight(service, std::ptr::null());
            CFRelease(service);
            Some(r)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_left_out_is_named() {
        let d = std::env::temp_dir().join(format!("relic5-guarded-{}", std::process::id()));
        for f in ["Documents", "Documents (old)", "Downloads", "code"] {
            std::fs::create_dir_all(d.join(f)).unwrap();
        }
        std::fs::write(d.join("Desktop"), "a file").unwrap();
        let (home, asked) = (d.to_str().unwrap(), |f: &[&str]| f.iter().map(|f| f.to_string()).collect::<Vec<_>>());
        assert_eq!(leave_out(home, &asked(&["Desktop", "Documents"])), (vec![format!("{home}/Documents")], asked(&["~/Documents", "~/Documents (old)"])));
        assert_eq!(leave_out(home, &asked(&["Downloads"])).1, ["~/Downloads"]);
        assert_eq!(leave_out(home, &[]), (vec![], vec![]));
        assert_eq!(leave_out("/no/such/home", &asked(&["Downloads"])), (vec![], vec![]));
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_says_it_without_a_question() {
        assert!(matches!(tcc::may("AllFiles"), Some(0..=2)), "the function is there and answers");
        assert!(FOLDERS.iter().all(|f| matches!(tcc::may(&format!("{f}Folder")), Some(0..=2))));
    }
}

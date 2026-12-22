//! Files from and to the phone. Everything the phone names stays inside the user's home folder.
use crate::store::home;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

pub fn downloads_dir() -> PathBuf {
    home().join("Downloads").join("Orbit")
}

/// shortcut: home\Pictures, not the Known Folder (misses a Pictures moved to OneDrive); ask Windows when someone needs it
pub fn pictures_dir() -> PathBuf {
    let d = home().join("Pictures");
    let _ = fs::create_dir_all(&d);
    d
}

/// A file name from the phone, made safe to write: no folders, no hidden files, no control characters.
pub fn safe_name(name: &str) -> String {
    let base = name.replace('\\', "/");
    let base = base.rsplit('/').next().unwrap_or("").trim().trim_start_matches('.');
    let bad = |c: char| c.is_control() || (cfg!(windows) && "<>:\"|?*".contains(c));
    let s: String = base.chars().filter(|c| !bad(*c)).take(180).collect();
    let s = s.trim_end_matches(['.', ' ']).to_string(); // Windows drops these silently
    if s.is_empty() { "file".into() } else { s }
}

pub fn unique_path(folder: &Path, name: &str) -> PathBuf {
    let (stem, ext) = match name.rfind('.') {
        Some(i) if i > 0 => (&name[..i], &name[i..]),
        _ => (name, ""),
    };
    let taken = |p: &Path| p.exists() || part(p).exists();
    let mut p = folder.join(name);
    let mut n = 1;
    while taken(&p) {
        p = folder.join(format!("{stem} ({n}){ext}"));
        n += 1;
    }
    p
}

pub fn part(p: &Path) -> PathBuf {
    let mut s = p.as_os_str().to_owned();
    s.push(".part");
    s.into()
}

/// The real path, without Windows' "\\?\" prefix (the phone and people should never see it).
/// `\\host\share`: touching it makes Windows log in to that host, handing it a password hash. Never from the phone.
pub fn network_path(p: &str) -> bool {
    p.starts_with(r"\\") || p.starts_with("//")
}

pub fn real(p: &Path) -> std::io::Result<PathBuf> {
    if network_path(&p.to_string_lossy()) {
        return Err(std::io::Error::new(std::io::ErrorKind::PermissionDenied, "network paths aren't allowed"));
    }
    let r = p.canonicalize()?;
    let s = r.to_string_lossy();
    Ok(match s.strip_prefix(r"\\?\") {
        Some(rest) if rest.as_bytes().get(1) == Some(&b':') => PathBuf::from(rest),
        _ => r,
    })
}

/// A path as the phone sees it: forward slashes everywhere (Windows accepts them back).
pub fn shown(p: &Path) -> String {
    p.to_string_lossy().replace('\\', "/")
}

fn inside_home(p: &Path) -> bool {
    match (real(p), real(&home())) {
        (Ok(p), Ok(h)) => p.starts_with(h),
        _ => false,
    }
}

/// Where a file from the phone lands: `to` (a folder in home the phone browsed to) or Downloads/Orbit,
/// plus the folder path it had on the phone.
pub fn save_folder(to: &str, rel: &str) -> std::io::Result<PathBuf> {
    let mut base = downloads_dir();
    if !to.is_empty() && !network_path(to) && Path::new(to).is_dir() && inside_home(Path::new(to)) {
        base = PathBuf::from(to);
    }
    let mut folder = base;
    for p in rel.replace('\\', "/").split('/').filter(|p| !p.trim_matches([' ', '.']).is_empty()).take(16) {
        folder.push(safe_name(p));
    }
    fs::create_dir_all(&folder)?;
    if !inside_home(&folder) {
        folder = downloads_dir(); // a symlinked folder pointing out of home
        fs::create_dir_all(&folder)?;
    }
    Ok(folder)
}

/// A folder in home for the phone's Files tab: folders first, then files, newest first within each.
pub fn list_dir(path: &str) -> std::io::Result<Value> {
    let h = real(&home())?;
    let mut real = if path.is_empty() {
        fs::create_dir_all(downloads_dir())?;
        real(&downloads_dir())?
    } else {
        real(Path::new(path)).unwrap_or_else(|_| h.clone())
    };
    if !real.is_dir() || !real.starts_with(&h) {
        real = h.clone();
    }
    let mut items = vec![];
    for e in fs::read_dir(&real)?.flatten() {
        let name = e.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') || hidden(&e) {
            continue;
        }
        let Ok(md) = e.metadata() else { continue };
        let mtime = md.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map(|d| d.as_secs()).unwrap_or(0);
        items.push(json!({"name": name, "dir": md.is_dir(), "size": if md.is_dir() { 0 } else { md.len() }, "mtime": mtime}));
    }
    items.sort_by_key(|i| (!i["dir"].as_bool().unwrap_or(false), std::cmp::Reverse(i["mtime"].as_u64().unwrap_or(0))));
    items.truncate(2000);
    Ok(json!({"path": shown(&real), "home": shown(&h), "items": items}))
}

#[cfg(windows)]
fn hidden(e: &fs::DirEntry) -> bool {
    use std::os::windows::fs::MetadataExt;
    e.metadata().map(|m| m.file_attributes() & 0x6 != 0).unwrap_or(false) // hidden or system (desktop.ini, NTUSER.DAT)
}

#[cfg(not(windows))]
fn hidden(_: &fs::DirEntry) -> bool {
    false
}

/// (file, folder path relative to the picked item's parent) for a file or a whole folder; links skipped.
pub fn walk_files(path: &Path, limit: usize) -> Vec<(PathBuf, String)> {
    let Ok(path) = real(path) else { return vec![] };
    if path.is_file() {
        return vec![(path, String::new())];
    }
    let parent = path.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut out = vec![];
    let mut stack = vec![path];
    while let Some(dir) = stack.pop() {
        let Ok(rd) = fs::read_dir(&dir) else { continue };
        let mut entries: Vec<_> = rd.flatten().collect();
        entries.sort_by_key(|e| e.file_name());
        let rel = dir.strip_prefix(&parent).map(|r| r.to_string_lossy().replace('\\', "/")).unwrap_or_default();
        for e in entries {
            let Ok(ft) = e.file_type() else { continue };
            if ft.is_symlink() {
                continue;
            }
            if ft.is_dir() {
                stack.push(e.path());
            } else if ft.is_file() {
                out.push((e.path(), rel.clone()));
                if out.len() >= limit {
                    return out;
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_network_paths() {
        assert!(network_path(r"\\evil\share") && network_path("//evil/share"));
        assert!(!network_path(r"C:\Users\me") && !network_path("/home/me"));
        assert!(real(Path::new(r"\\evil\share")).is_err());
    }

    #[test]
    fn names() {
        assert_eq!(safe_name("../../.bashrc"), "bashrc");
        assert_eq!(safe_name("a/b\\c.jpg"), "c.jpg");
        assert_eq!(safe_name(""), "file");
    }

    #[test]
    fn folders_stay_home() {
        let d = std::env::temp_dir().join(format!("orbit-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("Docs/deep")).unwrap();
        fs::write(d.join("Docs/deep/a.txt"), b"x").unwrap();
        // tests share one process: point HOME at the temp folder for all of them here
        std::env::set_var(if cfg!(windows) { "USERPROFILE" } else { "HOME" }, &d);
        let docs = real(&d.join("Docs")).unwrap();
        assert_eq!(save_folder(docs.to_str().unwrap(), "Trip/../day 1").unwrap(), docs.join("Trip").join("day 1"));
        assert!(save_folder("/etc", "").unwrap().starts_with(&d));
        assert_eq!(list_dir("/etc").unwrap()["path"], json!(shown(&real(&d).unwrap())));
        let w = walk_files(&docs.join("deep"), 10);
        assert_eq!(w.len(), 1);
        assert_eq!(w[0].1, "deep");
        fs::write(docs.join("x.txt"), b"1").unwrap();
        assert!(unique_path(&docs, "x.txt").ends_with("x (1).txt"));
        let _ = fs::remove_dir_all(&d);
    }
}

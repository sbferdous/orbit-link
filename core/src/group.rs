//! "My devices": the devices this device trusts, kept in `group.json`.
//! Members tell each other who joined and who was removed; per device id the latest add or removal wins.
//! shortcut: any member may add or remove (fine for one person's or one family's devices); records travel only over
//! authenticated links between members, so they aren't signed. Upgrade to signed records / owner devices if groups
//! ever get shared more widely.

use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::Mutex;

use anyhow::Result;
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize, uniffi::Record)]
pub struct Info {
    pub name: String,
    /// phone, tablet, laptop, desktop
    pub kind: String,
    /// android, ios, windows, macos, linux
    pub os: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Member {
    #[serde(flatten)]
    pub info: Info,
    /// When it was (last) added, ms since 1970.
    pub at: u64,
    /// This device's answers to "ask" capabilities for that member: capability → allowed. Never shared.
    #[serde(default)]
    pub perms: BTreeMap<String, bool>,
    /// Its direct addresses last seen, to reach it quickly next time. Never shared.
    #[serde(default)]
    pub addrs: Vec<String>,
}

/// What members tell each other: everyone they trust and everyone removed.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Digest {
    pub members: BTreeMap<String, (Info, u64)>,
    pub removed: BTreeMap<String, u64>,
}

#[derive(Default, Serialize, Deserialize)]
struct Data {
    members: BTreeMap<String, Member>,
    removed: BTreeMap<String, u64>,
}

pub struct Group {
    path: PathBuf,
    data: Mutex<Data>,
}

/// At most this many devices in a group: a member can't flood the list.
const MAX_MEMBERS: usize = 64;

impl Info {
    /// Names and kinds of a sensible length, whoever sent them.
    pub fn tidy(self) -> Info {
        let short = |s: String, n: usize| s.chars().take(n).collect::<String>();
        Info { name: short(self.name, 64), kind: short(self.kind, 16), os: short(self.os, 16) }
    }
}

/// No record dated more than a day ahead: a wrong or forged clock can't make one that nothing beats.
fn clamp(at: u64) -> u64 {
    at.min(now_ms() + 86_400_000)
}

pub fn now_ms() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

impl Group {
    pub fn load(path: PathBuf) -> Result<Group> {
        let data = match std::fs::read(&path) {
            Ok(b) => serde_json::from_slice(&b)?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Data::default(),
            Err(e) => return Err(e.into()),
        };
        Ok(Group { path, data: Mutex::new(data) })
    }

    fn save(&self, d: &Data) {
        // written beside, then renamed: a crash mid-write never leaves a half file
        let tmp = self.path.with_extension("json.tmp");
        let ok = serde_json::to_vec_pretty(d).map_err(anyhow::Error::from).and_then(|b| {
            crate::write_private(&tmp, &b, true)?;
            Ok(std::fs::rename(&tmp, &self.path)?)
        });
        if let Err(e) = ok {
            tracing::warn!("couldn't save the device list: {e:#}");
        }
    }

    pub fn get(&self, id: &str) -> Option<Member> {
        self.data.lock().unwrap().members.get(id).cloned()
    }

    pub fn members(&self) -> Vec<(String, Member)> {
        self.data.lock().unwrap().members.iter().map(|(k, v)| (k.clone(), v.clone())).collect()
    }

    /// The time for a new record about `id`: now, but always after every record about it seen so far, so a
    /// removal beats the add it was made against even when this device's clock is behind.
    fn next(d: &Data, id: &str) -> u64 {
        let seen = d.members.get(id).map(|m| m.at).max(d.removed.get(id).copied()).unwrap_or(0);
        now_ms().max(seen + 1)
    }

    pub fn add(&self, id: &str, info: Info) {
        let mut d = self.data.lock().unwrap();
        let at = Self::next(&d, id);
        let info = info.tidy();
        d.removed.remove(id);
        let m = d.members.entry(id.to_string()).or_insert_with(|| Member { info: info.clone(), at: 0, perms: Default::default(), addrs: vec![] });
        m.info = info;
        m.at = at;
        self.save(&d);
    }

    pub fn remove(&self, id: &str) {
        let mut d = self.data.lock().unwrap();
        let at = Self::next(&d, id);
        d.members.remove(id);
        d.removed.insert(id.to_string(), at);
        self.save(&d);
    }

    /// A member said who it is (its own name, kind, os are its to tell).
    pub fn update(&self, id: &str, info: Info, addrs: Vec<String>) {
        let info = info.tidy();
        let addrs: Vec<String> = addrs.into_iter().take(16).collect();
        let mut d = self.data.lock().unwrap();
        let Some(m) = d.members.get_mut(id) else { return };
        if m.info == info && (addrs.is_empty() || m.addrs == addrs) {
            return;
        }
        m.info = info;
        if !addrs.is_empty() {
            m.addrs = addrs;
        }
        self.save(&d);
    }

    pub fn set_perm(&self, id: &str, cap: &str, allowed: Option<bool>) {
        let mut d = self.data.lock().unwrap();
        let Some(m) = d.members.get_mut(id) else { return };
        match allowed {
            Some(a) => m.perms.insert(cap.to_string(), a),
            None => m.perms.remove(cap),
        };
        self.save(&d);
    }

    pub fn digest(&self) -> Digest {
        let d = self.data.lock().unwrap();
        Digest {
            members: d.members.iter().map(|(k, m)| (k.clone(), (m.info.clone(), m.at))).collect(),
            removed: d.removed.clone(),
        }
    }

    /// Takes in what another member knows. `me` is this device's id (never added or removed by others).
    /// Returns true when something changed.
    pub fn merge(&self, me: &str, other: Digest) -> bool {
        let mut d = self.data.lock().unwrap();
        let mut changed = false;
        for (id, at) in other.removed {
            let at = clamp(at);
            if id == me {
                continue;
            }
            let added = d.members.get(&id).map(|m| m.at).unwrap_or(0);
            let known = d.removed.get(&id).copied().unwrap_or(0);
            if at > added && at > known {
                d.members.remove(&id);
                d.removed.insert(id, at);
                changed = true;
            }
        }
        for (id, (info, at)) in other.members {
            let at = clamp(at);
            let full = d.members.len() >= MAX_MEMBERS;
            if id == me || d.removed.get(&id).is_some_and(|r| *r >= at) {
                continue;
            }
            match d.members.get_mut(&id) {
                Some(m) if m.at >= at => {}
                Some(m) => {
                    m.at = at;
                    changed = true;
                }
                None if full => {}
                None => {
                    d.removed.remove(&id);
                    d.members.insert(id, Member { info: info.tidy(), at, perms: Default::default(), addrs: vec![] });
                    changed = true;
                }
            }
        }
        if changed {
            self.save(&d);
        }
        changed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn g(name: &str) -> Group {
        let p = std::env::temp_dir().join(format!("orbit-group-{}-{name}.json", std::process::id()));
        let _ = std::fs::remove_file(&p);
        Group::load(p).unwrap()
    }
    fn info(n: &str) -> Info {
        Info { name: n.into(), kind: "phone".into(), os: "android".into() }
    }

    #[test]
    fn removal_wins_over_older_add_and_newer_add_wins_back() {
        let (a, c) = (g("a"), g("c"));
        a.add("b", info("B"));
        c.merge("c", a.digest());
        assert!(c.get("b").is_some(), "C learns about B from A");
        std::thread::sleep(std::time::Duration::from_millis(2));
        c.remove("b");
        assert!(!a.merge("a", Digest { members: a.digest().members, removed: Default::default() }), "nothing new");
        a.merge("a", c.digest());
        assert!(a.get("b").is_none(), "A learns B was removed");
        // an old list from someone offline doesn't bring B back
        let mut old = Digest::default();
        old.members.insert("b".into(), (info("B"), 1));
        assert!(!a.merge("a", old));
        // pairing B again later does
        std::thread::sleep(std::time::Duration::from_millis(2));
        c.add("b", info("B"));
        assert!(a.merge("a", c.digest()));
        assert!(a.get("b").is_some());
        // nobody removes or adds me
        let mut rm = Digest::default();
        rm.removed.insert("a".into(), u64::MAX);
        rm.members.insert("a".into(), (info("A"), u64::MAX));
        assert!(!a.merge("a", rm));
    }

    #[test]
    fn forged_or_wrong_clocks_cant_lock_anyone_in_or_out() {
        let (a, c) = (g("clock-a"), g("clock-c"));
        // a device whose clock is an hour ahead added B; C's clock is right, and C's removal still wins
        let mut ahead = Digest::default();
        ahead.members.insert("b".into(), (info("B"), now_ms() + 3_600_000));
        c.merge("c", ahead.clone());
        a.merge("a", ahead);
        c.remove("b");
        a.merge("a", c.digest());
        assert!(a.get("b").is_none(), "the removal beat the add from the fast clock");
        // a removal dated far in the future is cut to a day ahead, so pairing B again still brings it back
        let mut forged = Digest::default();
        forged.removed.insert("d".into(), u64::MAX);
        a.add("d", info("D"));
        a.merge("a", forged);
        assert!(a.get("d").is_none());
        a.add("d", info("D"));
        assert!(a.get("d").is_some());
        c.merge("c", a.digest());
        assert!(c.get("d").is_some(), "and the others agree");
        // a member can't flood the list or send endless names
        let mut flood = Digest::default();
        for i in 0..500 {
            flood.members.insert(format!("x{i}"), (Info { name: "n".repeat(10_000), ..info("X") }, 1));
        }
        c.merge("c", flood);
        assert!(c.members().len() <= MAX_MEMBERS);
        assert!(c.members().iter().all(|(_, m)| m.info.name.chars().count() <= 64));
    }

    #[test]
    fn kept_on_disk_with_private_answers() {
        let a = g("disk");
        a.add("b", info("B"));
        a.set_perm("b", "sms.read", Some(true));
        let again = Group::load(a.path.clone()).unwrap();
        assert_eq!(again.get("b").unwrap().perms.get("sms.read"), Some(&true));
        assert!(serde_json::to_string(&a.digest()).unwrap().find("sms.read").is_none(), "answers aren't shared");
    }
}

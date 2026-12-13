//! Where things live, the certificate, pairing and paired phones. Same files and formats as desktop/orbitd.py,
//! so a computer can switch between the two services without pairing again.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

pub fn config_dir() -> PathBuf {
    if let Some(d) = std::env::var_os("ORBIT_CONFIG") {
        return d.into(); // tests and side-by-side runs
    }
    if cfg!(windows) {
        PathBuf::from(std::env::var_os("APPDATA").unwrap_or_default()).join("Orbit Link")
    } else {
        std::env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).unwrap_or_else(|| home().join(".config")).join("orbit")
    }
}

pub fn home() -> PathBuf {
    PathBuf::from(std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).unwrap_or_default())
}

pub fn read_json(p: &Path, default: Value) -> Value {
    fs::read(p).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(default)
}

/// Write via a temp file and rename, so a crash never leaves half a file. Private to this user on Unix.
pub fn write_json(p: &Path, v: &Value) -> std::io::Result<()> {
    if let Some(d) = p.parent() {
        fs::create_dir_all(d)?;
    }
    let tmp = p.with_extension("tmp");
    fs::write(&tmp, serde_json::to_vec(v)?)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&tmp, fs::Permissions::from_mode(0o600))?;
    }
    fs::rename(tmp, p)
}

pub fn sha256_hex(b: &[u8]) -> String {
    Sha256::digest(b).iter().map(|x| format!("{x:02x}")).collect()
}

pub fn random_hex(bytes: usize) -> String {
    let mut b = vec![0u8; bytes];
    getrandom::fill(&mut b).expect("no randomness");
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// Constant-time string compare (pairing codes, token hashes).
pub fn same(a: &str, b: &str) -> bool {
    a.len() == b.len() && a.bytes().zip(b.bytes()).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

pub fn now() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// Pairing code check: unexpired, not burned by 5 failures, constant-time.
pub fn code_ok(given: &str, pairing: &Value, now: f64) -> bool {
    let Some(code) = pairing.get("code").and_then(Value::as_str) else { return false };
    if now > pairing.get("expires").and_then(Value::as_f64).unwrap_or(0.0) || pairing.get("fails").and_then(Value::as_u64).unwrap_or(0) >= 5 {
        return false;
    }
    same(&given.trim().to_uppercase(), &code.to_uppercase())
}

/// A known phone's record, if the token is one we paired; updates its last_seen.
pub fn authorize(token: &str) -> Option<Value> {
    let path = config_dir().join("devices.json");
    let mut devices = read_json(&path, json!({}));
    let h = sha256_hex(token.as_bytes());
    let key = devices.as_object()?.keys().find(|k| same(k, &h))?.clone();
    devices[&key]["last_seen"] = json!(now());
    let _ = write_json(&path, &devices);
    Some(devices[&key].clone())
}

/// A new phone with the right code gets a token; only its hash is kept. The code works once.
pub fn pair(code: &str, name: &str) -> Option<String> {
    let path = config_dir().join("pairing.json");
    let mut pairing = read_json(&path, Value::Null);
    if !code_ok(code, &pairing, now() as f64) {
        if pairing.is_object() {
            pairing["fails"] = json!(pairing["fails"].as_u64().unwrap_or(0) + 1);
            let _ = write_json(&path, &pairing);
        }
        return None;
    }
    let _ = fs::remove_file(&path);
    let mut raw = [0u8; 32];
    getrandom::fill(&mut raw).ok()?;
    use base64::Engine;
    let token = base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(raw);
    let dpath = config_dir().join("devices.json");
    let mut devices = read_json(&dpath, json!({}));
    let name: String = name.chars().take(60).collect();
    devices[sha256_hex(token.as_bytes())] =
        json!({"name": if name.is_empty() { "Phone".into() } else { name }, "paired": now(), "last_seen": now()});
    write_json(&dpath, &devices).ok()?;
    Some(token)
}

/// Make a one-time pairing code (6 characters, 5 minutes) and return it.
pub fn new_pairing_code() -> String {
    const ABC: &[u8] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    let mut b = [0u8; 6];
    getrandom::fill(&mut b).expect("no randomness");
    let code: String = b.iter().map(|x| ABC[*x as usize % ABC.len()] as char).collect();
    let _ = write_json(&config_dir().join("pairing.json"), &json!({"code": code, "expires": now() + 300, "fails": 0}));
    code
}

/// The self-signed certificate (EC P-256), made once. Returns (cert DER, key DER, SHA-256 fingerprint hex).
pub fn ensure_cert() -> std::io::Result<(Vec<u8>, Vec<u8>, String)> {
    let dir = config_dir().join("tls");
    let (cp, kp) = (dir.join("cert.pem"), dir.join("key.pem"));
    if !(cp.exists() && kp.exists()) {
        fs::create_dir_all(&dir)?;
        let key = rcgen::KeyPair::generate_for(&rcgen::PKCS_ECDSA_P256_SHA256).map_err(std::io::Error::other)?;
        let mut params = rcgen::CertificateParams::new(Vec::<String>::new()).map_err(std::io::Error::other)?;
        params.distinguished_name.push(rcgen::DnType::CommonName, format!("orbit-{}", host()));
        let cert = params.self_signed(&key).map_err(std::io::Error::other)?;
        fs::write(&kp, key.serialize_pem())?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&kp, fs::Permissions::from_mode(0o600))?;
        }
        fs::write(&cp, cert.pem())?;
    }
    let cert = pem_der(&fs::read_to_string(&cp)?).ok_or_else(|| std::io::Error::other("bad cert.pem"))?;
    let key = pem_der(&fs::read_to_string(&kp)?).ok_or_else(|| std::io::Error::other("bad key.pem"))?;
    let fp = sha256_hex(&cert);
    Ok((cert, key, fp))
}

/// The first PEM block's bytes.
pub fn pem_der(pem: &str) -> Option<Vec<u8>> {
    use base64::Engine;
    let body: String = pem.lines().skip_while(|l| !l.starts_with("-----BEGIN")).skip(1)
        .take_while(|l| !l.starts_with("-----END")).collect();
    base64::engine::general_purpose::STANDARD.decode(body.trim()).ok()
}

pub fn host() -> String {
    gethostname::gethostname().to_string_lossy().into_owned()
}

/// A note from either side -> stored form, or None. Keeps a valid id so edits replace the same note.
pub fn clean_note(n: &Value, now: u64) -> Option<Value> {
    let text: String = n.get("text")?.as_str()?.trim().chars().take(2000).collect();
    if text.is_empty() {
        return None;
    }
    let id = n.get("id").and_then(Value::as_str).filter(|s| s.len() == 12 && s.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()))
        .map(str::to_owned).unwrap_or_else(|| random_hex(6));
    Some(json!({"id": id, "text": text, "done": n.get("done").and_then(Value::as_bool).unwrap_or(false),
                "time": n.get("time").and_then(Value::as_u64).unwrap_or(now)}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codes() {
        let p = json!({"code": "ABC234", "expires": 100.0, "fails": 0});
        assert!(code_ok(" abc234 ", &p, 50.0));
        assert!(!code_ok("ABC235", &p, 50.0));
        assert!(!code_ok("ABC234", &p, 101.0));
        assert!(!code_ok("ABC234", &json!({"code": "ABC234", "expires": 100.0, "fails": 5}), 50.0));
        assert!(!code_ok("ABC234", &Value::Null, 50.0));
    }

    #[test]
    fn notes() {
        assert!(clean_note(&json!({"text": "  "}), 1).is_none());
        let n = clean_note(&json!({"text": "milk", "id": "0123456789ab"}), 7).unwrap();
        assert_eq!((n["id"].as_str(), n["time"].as_u64()), (Some("0123456789ab"), Some(7)));
        assert_ne!(clean_note(&json!({"text": "x", "id": "../../etc"}), 1).unwrap()["id"], "../../etc");
    }

    #[test]
    fn same_and_pem() {
        assert!(same("abc", "abc") && !same("abc", "abd") && !same("ab", "abc"));
        assert_eq!(pem_der("-----BEGIN X-----\nAQID\n-----END X-----\n"), Some(vec![1, 2, 3]));
    }
}

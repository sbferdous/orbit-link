//! Several devices in one process, talking over real links (direct, on this machine).
use super::*;
use std::sync::Mutex as M;

#[derive(Default)]
struct Fake {
    log: M<Vec<String>>,
    /// The owner's answer to "may … use …?".
    answer: M<Option<bool>>,
    asked: AtomicUsize,
    /// The owner says no to "Add … to your devices?".
    refuse_pair: std::sync::atomic::AtomicBool,
}

impl Platform for Fake {
    fn handle(&self, from: String, request: String) -> String {
        self.log.lock().unwrap().push(format!("handle {} {request}", &from[..4]));
        json!({"ok": true, "you": from}).to_string()
    }
    fn event(&self, _from: String, event: String) {
        self.log.lock().unwrap().push(format!("event {event}"));
    }
    fn ask(&self, _from: String, cap: String) -> Option<bool> {
        self.asked.fetch_add(1, Ordering::SeqCst);
        std::thread::sleep(Duration::from_millis(50)); // the owner reads the question
        self.log.lock().unwrap().push(format!("ask {cap}"));
        *self.answer.lock().unwrap()
    }
    fn confirm(&self, name: String, _kind: String) -> bool {
        self.log.lock().unwrap().push(format!("confirm {name}"));
        !self.refuse_pair.load(Ordering::SeqCst)
    }
    fn file(&self, _from: String, name: String, path: String) {
        self.log.lock().unwrap().push(format!("file {name} {path}"));
    }
    fn progress(&self, _: String, _: u64, _: u64) {}
    fn changed(&self) {}
}

impl Fake {
    fn saw(&self, what: &str) -> bool {
        self.log.lock().unwrap().iter().any(|l| l.contains(what))
    }
}

async fn device(base: &Path, name: &str, kind: &str) -> (Node, Arc<Fake>) {
    let fake = Arc::new(Fake::default());
    let me = Info { name: name.into(), kind: kind.into(), os: "linux".into() };
    let n = Node::start(&base.join(name), &base.join(name).join("inbox"), me, vec![format!("{kind}.things")], fake.clone()).await.unwrap();
    (n, fake)
}

async fn until(what: &str, f: impl Fn() -> bool) {
    for _ in 0..100 {
        if f() {
            return;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    panic!("waited 10 s for: {what}");
}

fn has(n: &Node, id: &str) -> bool {
    n.devices().iter().any(|d| d.id == id)
}

#[tokio::test(flavor = "multi_thread")]
async fn phones_pair_join_a_group_ask_send_and_remove() {
    let base = std::env::temp_dir().join(format!("orbit-core-group-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&base);
    let (a, fa) = device(&base, "phone-a", "phone").await;
    let (b, fb) = device(&base, "phone-b", "phone").await;
    let (c, _fc) = device(&base, "laptop-c", "laptop").await;

    // wrong codes are refused and add nothing, and don't spoil the right one for whoever is really pairing
    let link = a.pair_link();
    let at = link.find("&s=").unwrap() + 3;
    let mut wrong = link.clone();
    wrong.replace_range(at..at + 4, if &link[at..at + 4] == "0000" { "1111" } else { "0000" });
    for _ in 0..6 {
        assert!(b.join(&wrong).await.unwrap_err().to_string().contains("wrong pairing code"));
    }
    assert!(a.devices().is_empty() && b.devices().is_empty());
    assert!(!fa.saw("confirm"), "the owner is only asked about a right code");

    // B scans A's code: both know each other, by name and kind, and see what the other can do
    let id = b.join(&link).await.unwrap();
    assert_eq!(id, a.id());
    let ad = b.devices();
    assert_eq!((ad[0].name.as_str(), ad[0].kind.as_str(), ad[0].online), ("phone-a", "phone", true));
    assert_eq!(ad[0].caps, vec!["phone.things".to_string()]);
    until("A lists B", || has(&a, &b.id())).await;

    assert!(fa.saw("confirm phone-b"), "A's owner said yes to phone-b by name");

    // a code works once
    assert!(c.join(&link).await.is_err());

    // someone who photographed a code still needs the owner's yes
    _fc.refuse_pair.store(false, Ordering::SeqCst);
    fb.refuse_pair.store(true, Ordering::SeqCst);
    assert!(c.join(&b.pair_link()).await.unwrap_err().to_string().contains("said no"));
    assert!(!has(&b, &c.id()) && !has(&c, &b.id()));
    fb.refuse_pair.store(false, Ordering::SeqCst);

    // C pairs with B only, and A learns about C through B; A then reaches C directly
    c.join(&b.pair_link()).await.unwrap();
    until("A learns about C", || has(&a, &c.id())).await;
    assert!(has(&c, &a.id()), "C learns about A from B's list");
    let r: Value = serde_json::from_str(&a.request(&c.id(), r#"{"t":"ring"}"#).await.unwrap()).unwrap();
    assert_eq!(r["you"], a.id(), "C's app answered A, and knows it's A");

    // private things ask C's owner once; "no" is remembered; unknown kinds never reach the app
    *_fc.answer.lock().unwrap() = Some(false);
    let cid = c.id();
    let (r1, r2) = tokio::join!(a.request(&cid, r#"{"t":"sms_threads"}"#), a.request(&cid, r#"{"t":"sms_threads"}"#));
    for r in [r1, r2] {
        assert!(r.unwrap().contains("not allowed"));
    }
    assert_eq!(_fc.asked.load(Ordering::SeqCst), 1, "two requests at once ask once");
    assert!(a.request(&c.id(), r#"{"t":"made_up"}"#).await.unwrap().contains("not allowed"));
    c.set_permission(&a.id(), "sms.read", Some(true));
    assert!(a.request(&c.id(), r#"{"t":"sms_threads"}"#).await.unwrap().contains("\"ok\":true"));

    // events: told things arrive; tapping on B's screen needs B's yes, which isn't given (no answer)
    a.event(&b.id(), r#"{"t":"notif","title":"hi"}"#).await.unwrap();
    a.event(&b.id(), r#"{"t":"touch","x":1}"#).await.unwrap();
    until("B gets the notification", || fb.saw("\"title\":\"hi\"")).await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(!fb.saw("\"x\":1"), "the tap was refused");

    // a file: arrives whole, under a safe name, beside an existing one
    let src = base.join("../photo of us.jpg");
    let data: Vec<u8> = (0..3_000_000u32).map(|i| (i % 251) as u8).collect();
    std::fs::write(&src, &data).unwrap();
    std::fs::create_dir_all(base.join("phone-b/inbox")).unwrap();
    std::fs::write(base.join("phone-b/inbox/photo of us.jpg"), b"older").unwrap();
    a.send_file(&b.id(), src.to_str().unwrap(), "t1").await.unwrap();
    let got = base.join("phone-b/inbox/photo of us (1).jpg");
    assert_eq!(std::fs::read(&got).unwrap(), data);
    assert!(fb.saw("file photo of us.jpg"));
    // the same from an open file, as Android hands over a photo
    #[cfg(unix)]
    {
        use std::os::fd::IntoRawFd;
        let fd = std::fs::File::open(&src).unwrap().into_raw_fd();
        a.send_fd(&b.id(), fd, "from gallery.jpg", data.len() as u64, "t2").await.unwrap();
        assert_eq!(std::fs::read(base.join("phone-b/inbox/from gallery.jpg")).unwrap(), data);
    }
    std::fs::remove_file(&src).unwrap();

    // A removes the lost laptop C: B hears of it, and C can no longer ask either of them
    a.remove(&c.id());
    until("B forgets C", || !has(&b, &c.id())).await;
    assert!(!has(&a, &c.id()));
    assert!(c.request(&a.id(), r#"{"t":"ring"}"#).await.is_err());
    assert!(!fa.saw(&format!("handle {}", &c.id()[..4])));

    for n in [a, b, c] {
        n.stop().await;
    }
    let _ = std::fs::remove_dir_all(&base);
}

#[test]
fn key_is_kept_and_private() {
    let d = std::env::temp_dir().join(format!("orbit-core-key-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    assert_eq!(load_key(&d).unwrap().to_bytes(), load_key(&d).unwrap().to_bytes());
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(d.join("device.key")).unwrap().permissions().mode() & 0o777, 0o600);
    }
    std::fs::remove_dir_all(&d).unwrap();
}

#[test]
fn names_are_made_safe() {
    assert_eq!(safe_name("../../etc/passwd"), "passwd");
    assert_eq!(safe_name("C:\\Users\\x\\a.txt"), "a.txt");
    assert_eq!(safe_name(".bashrc"), "bashrc");
    assert_eq!(safe_name("a<b>:c?.png"), "a_b__c_.png");
    assert_eq!(safe_name(""), "file");
    assert_eq!(safe_name(".."), "file");
    assert_eq!(safe_name("CON.txt"), "_CON.txt");
    assert_eq!(safe_name("lpt1"), "_lpt1");
    assert_eq!(safe_name("console.txt"), "console.txt");
    assert_eq!(safe_name("notes. . "), "notes");
    let long = safe_name(&"ভ".repeat(200)); // 3 bytes a letter
    assert!(long.len() <= 180 && long.chars().all(|c| c == 'ভ'));
}

#[test]
fn two_files_with_one_name_never_mix() {
    let d = std::env::temp_dir().join(format!("orbit-core-claim-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    std::fs::write(d.join("a.part"), b"someone's file really called a.part").unwrap();
    let (p1, part1, _) = claim(&d, "a").unwrap();
    let (p2, part2, _) = claim(&d, "a").unwrap();
    assert_ne!(p1, p2);
    assert_ne!(part1, part2);
    assert_eq!((p1.file_name().unwrap(), p2.file_name().unwrap()), ("a (1)".as_ref(), "a (2)".as_ref()), "\"a\" is skipped: its part name is taken");
    assert_eq!(std::fs::read(d.join("a.part")).unwrap(), b"someone's file really called a.part");
    std::fs::remove_dir_all(&d).unwrap();
}

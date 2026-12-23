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
    /// The app fails each time it is told the list changed.
    broken_list: std::sync::atomic::AtomicBool,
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
    fn changed(&self) {
        assert!(!self.broken_list.load(Ordering::SeqCst), "the app failed");
    }
    fn tunnel(&self, from: String, tunnel: Arc<Tunnel>) {
        self.log.lock().unwrap().push(format!("tunnel {}", &from[..4]));
        tunnel.clone().listen(Arc::new(Echo(tunnel)));
    }
}

/// The computer's side of a tunnel in these tests: says back what it hears, in capitals.
struct Echo(Arc<Tunnel>);
impl TunnelListener for Echo {
    fn text(&self, text: String) {
        self.0.send_text(text.to_uppercase());
        if text == "bye" {
            self.0.end(); // the goodbye above still arrives
        }
    }
    fn bytes(&self, data: Vec<u8>) {
        self.0.send_bytes(data);
    }
    fn closed(&self, _: bool) {}
}

#[derive(Default)]
struct Heard {
    got: M<Vec<Vec<u8>>>,
    closed: M<Option<bool>>,
}
impl TunnelListener for Heard {
    fn text(&self, text: String) {
        self.got.lock().unwrap().push(text.into_bytes());
    }
    fn bytes(&self, data: Vec<u8>) {
        self.got.lock().unwrap().push(data);
    }
    fn closed(&self, failed: bool) {
        *self.closed.lock().unwrap() = Some(failed);
    }
}

/// An app that fails on one message (an exception in Kotlin or Python reaches the core as a panic).
#[derive(Default)]
struct Fails(Heard);
impl TunnelListener for Fails {
    fn text(&self, text: String) {
        assert!(text != "BOOM", "the app failed on it");
        self.0.text(text)
    }
    fn bytes(&self, data: Vec<u8>) {
        self.0.bytes(data)
    }
    fn closed(&self, failed: bool) {
        self.0.closed(failed)
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_phone_tunnels_to_a_computer() {
    let base = std::env::temp_dir().join(format!("orbit-core-tunnel-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&base);
    let (phone, _) = device(&base, "phone", "phone").await;
    let fake = Arc::new(Fake::default());
    let me = Info { name: "laptop".into(), kind: "laptop".into(), os: "linux".into() };
    let laptop = Node::start(&base.join("laptop"), &base.join("laptop/inbox"), me, vec!["computer.use".into()], false, fake.clone())
        .await
        .unwrap();
    phone.join(&laptop.pair_link()).await.unwrap();
    assert!(fake.saw("confirm phone"), "a code on screen: the owner says yes");

    // a private code (handed over the old computer link) joins with no question, and a code shown on screen
    // meanwhile doesn't cancel it; each works once; a burst of private codes can't push out the one on screen
    let (tablet, _) = device(&base, "tablet", "tablet").await;
    let private = laptop.trusted_link();
    let shown = laptop.pair_link();
    tablet.join(&private).await.unwrap();
    for _ in 0..6 {
        laptop.trusted_link();
    }
    let (third, _) = device(&base, "third", "phone").await;
    third.join(&shown).await.unwrap();
    third.stop().await;
    assert!(!fake.saw("confirm tablet") && has(&laptop, &tablet.id()));
    let (other, _) = device(&base, "other", "phone").await;
    assert!(other.join(&private).await.is_err(), "used up");
    tablet.stop().await;
    other.stop().await;

    // a phone offers no computer to use: refused
    assert!(laptop.open_tunnel(&phone.id(), Arc::new(Heard::default())).await.is_err());
    // two at a time from one device (a tunnel holds a thread); one ending frees its place
    let (x, y) = (Arc::new(Heard::default()), Arc::new(Heard::default()));
    let t1 = phone.open_tunnel(&laptop.id(), x).await.unwrap();
    let _t2 = phone.open_tunnel(&laptop.id(), y).await.unwrap();
    assert!(phone.open_tunnel(&laptop.id(), Arc::new(Heard::default())).await.is_err(), "a third is refused");
    t1.end();
    drop(_t2);
    tokio::time::sleep(Duration::from_millis(500)).await;

    let heard = Arc::new(Heard::default());
    let t = phone.open_tunnel(&laptop.id(), heard.clone()).await.unwrap();
    assert!(fake.saw("tunnel"));
    let big: Vec<u8> = (0..3_000_000u32).map(|i| (i % 251) as u8).collect();
    assert!(t.send_text("hello".into()));
    assert!(t.send_bytes(vec![1, 2, 3]));
    assert!(t.send_bytes(big.clone()));
    assert!(t.send_text("bye".into()));
    until("all four back, then closed", || heard.closed.lock().unwrap().is_some()).await;
    let got = heard.got.lock().unwrap().clone();
    assert_eq!(got, vec![b"HELLO".to_vec(), vec![1, 2, 3], big, b"BYE".to_vec()]);
    assert_eq!(*heard.closed.lock().unwrap(), Some(false), "closed by the computer, not broken");
    assert!(!t.send_text("anyone?".into()), "nothing goes out on a closed tunnel");
    assert_eq!(t.queued(), 0, "a sender waiting for room isn't held forever by a closed one");

    // the app fails on a message: the tunnel ends as broken and it hears so, instead of a reader dying silently
    let failing = Arc::new(Fails::default());
    let t = phone.open_tunnel(&laptop.id(), failing.clone()).await.unwrap();
    assert!(t.send_text("ok".into()) && t.send_text("boom".into()));
    until("told it broke", || failing.0.closed.lock().unwrap().is_some()).await;
    assert_eq!(*failing.0.closed.lock().unwrap(), Some(true));
    assert_eq!(failing.0.got.lock().unwrap().clone(), vec![b"OK".to_vec()]);
    assert!(!t.send_text("anyone?".into()));
    assert!(t.send_bytes(vec![0; tunnel::MAX + 1]) == false);

    phone.stop().await;
    laptop.stop().await;
}

impl Fake {
    fn saw(&self, what: &str) -> bool {
        self.log.lock().unwrap().iter().any(|l| l.contains(what))
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn an_app_failing_on_list_changes_keeps_its_links() {
    let base = std::env::temp_dir().join(format!("orbit-core-broken-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&base);
    let (a, fa) = device(&base, "a", "phone").await;
    let (b, fb) = device(&base, "b", "tablet").await;
    fa.broken_list.store(true, Ordering::SeqCst);
    fb.broken_list.store(true, Ordering::SeqCst);
    b.join(&a.pair_link()).await.unwrap();
    for _ in 0..3 {
        let r: Value = serde_json::from_str(&b.request(&a.id(), r#"{"t":"ring"}"#).await.unwrap()).unwrap();
        assert_eq!(r["ok"], true, "still answers");
    }
    a.stop().await;
    b.stop().await;
}

async fn device(base: &Path, name: &str, kind: &str) -> (Node, Arc<Fake>) {
    let fake = Arc::new(Fake::default());
    let me = Info { name: name.into(), kind: kind.into(), os: "linux".into() };
    let n = Node::start(&base.join(name), &base.join(name).join("inbox"), me, vec![format!("{kind}.things")], false, fake.clone()).await.unwrap();
    (n, fake)
}

/// Off by default: at home nothing outside is contacted, and the code names no server.
#[tokio::test(flavor = "multi_thread")]
async fn at_home_no_server_is_used() {
    let base = std::env::temp_dir().join(format!("orbit-core-home-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&base);
    let (a, _) = device(&base, "phone", "phone").await;
    assert!(!a.online(3).await, "no relay is picked");
    let link = a.pair_link();
    assert!(!link.contains("https"), "{link}");
    assert!(a.inner.ep.addr().relay_urls().next().is_none());
    a.stop().await;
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

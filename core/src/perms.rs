//! What another device in my group may make this device do, checked in the core before any app code runs.
//! Names follow core/CAPABILITIES.md. Seen from the device that receives the request or event.

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Level {
    /// Any device in my group.
    Open,
    /// Each device needs this device's yes once (remembered per device, changeable in settings).
    Ask,
}

/// A request another device sends (it waits for the answer). None: refused, whatever the device.
pub fn request(t: &str) -> Option<(&'static str, Level)> {
    use Level::*;
    Some(match t {
        "ping" | "subscribe" | "unsubscribe" | "notif_unsubscribe" => ("link", Open),  // stopping is always fine
        "stats" | "top" | "phone_stats" => ("stats.read", Open),
        "ring" | "ring_stop" => ("find.ring", Open),
        "clip_set" => ("clipboard.sync", Open),
        "share_text" => ("share.text", Open),
        "media" | "media_ctl" | "media_vol" | "media_seek" => ("media.control", Open),
        "volume" => ("volume.set", Open),
        "brightness" | "monitor" => ("brightness.set", Open),
        "awake" | "insomnia" => ("awake.keep", Open),
        "lapwall" | "lapart" | "wallpaper" | "app_icons" | "icon" => ("look", Open),
        "apps" => ("apps.list", Open),
        "move" | "scroll" | "button" | "key" | "text" => ("input.control", Ask),
        "sms_threads" | "sms_thread" => ("sms.read", Ask),
        "sms_send" => ("sms.send", Ask),
        "calls" => ("calls.log", Ask),
        "call" => ("calls.dial", Ask),
        "notif_subscribe" => ("notify.mirror", Ask),
        "notif_reply" | "notif_dismiss" | "notif_action" => ("notify.act", Ask),
        "gallery" | "albums" | "photo" => ("photos.browse", Ask),
        "files" | "pull" | "lfiles" | "lpull" => ("files.browse", Ask),
        "contact_photos" => ("contacts.read", Ask),
        "mirror" | "screen" => ("screen.view", Ask),
        "launch" => ("apps.launch", Ask),
        "commands" | "command_save" | "command_delete" | "run" => ("commands.run", Ask),
        "kill" => ("process.manage", Ask),
        "torch" | "ringer" | "dnd" | "hotspot" => ("phone.switches", Ask),
        "notes" | "note_save" | "note_delete" => ("notes.sync", Ask),
        "adb_wifi" => ("debug.adb", Ask),
        _ => return None,
    })
}

/// An event another device pushes (no answer). None: dropped.
pub fn event(t: &str) -> Option<(&'static str, Level)> {
    use Level::*;
    Some(match t {
        // being told things is harmless: status, notifications, what's playing, a new text, the screen
        "phone" | "stats" | "ring_stopped" | "notifs" | "notif" | "notif_gone" | "media" | "clip" | "sms_new"
        | "appicon" | "mirror" | "share_text" | "alert" | "toast" | "received" | "notes" | "files_done" => ("told", Open),
        // being made to tap or type is not
        "touch" | "nav" | "type" => ("input.control", Ask),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn private_things_ask_and_unknown_is_refused() {
        for t in ["sms_threads", "sms_send", "calls", "gallery", "files", "pull", "run", "kill", "move", "key", "adb_wifi",
            "notif_subscribe", "notif_reply"] {
            assert_eq!(request(t).unwrap().1, Level::Ask, "{t}");
        }
        assert_eq!(event("touch").unwrap().1, Level::Ask);
        assert_eq!(request("ring").unwrap().1, Level::Open);
        // the core's own kinds never reach the app as requests
        for t in ["hello", "pair", "sync", "file", "made_up"] {
            assert!(request(t).is_none() && event(t).is_none(), "{t}");
        }
    }
}

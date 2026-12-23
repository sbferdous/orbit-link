//! The phone's touchpad and keyboard. Windows: SendInput. Elsewhere the Python service still does this.
//! Key names are the phone's (evdev names: "ENTER", "BACKSPACE", "A", "F5", or "KEY_ENTER").

#[cfg(windows)]
mod imp {
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::*;

    fn send(inputs: &[INPUT]) -> bool {
        unsafe { SendInput(inputs.len() as u32, inputs.as_ptr(), std::mem::size_of::<INPUT>() as i32) == inputs.len() as u32 }
    }

    fn mouse(flags: u32, dx: i32, dy: i32, data: i32) -> INPUT {
        INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT { dx, dy, mouseData: data as u32, dwFlags: flags, time: 0, dwExtraInfo: 0 } } }
    }

    fn kbd(vk: u16, scan: u16, flags: u32) -> INPUT {
        INPUT { r#type: INPUT_KEYBOARD, Anonymous: INPUT_0 { ki: KEYBDINPUT { wVk: vk, wScan: scan, dwFlags: flags, time: 0, dwExtraInfo: 0 } } }
    }

    pub fn move_by(dx: i32, dy: i32) -> bool {
        send(&[mouse(MOUSEEVENTF_MOVE, dx, dy, 0)])
    }

    /// One step = one wheel notch (WHEEL_DELTA = 120), as on Linux.
    pub fn scroll(dy: i32, dx: i32) -> bool {
        let mut v = vec![];
        if dy != 0 { v.push(mouse(MOUSEEVENTF_WHEEL, 0, 0, dy * 120)); }
        if dx != 0 { v.push(mouse(MOUSEEVENTF_HWHEEL, 0, 0, dx * 120)); }
        v.is_empty() || send(&v)
    }

    pub fn button(b: &str, action: &str) -> bool {
        let (down, up) = match b {
            "left" => (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right" => (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle" => (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
            _ => return false,
        };
        let mut v = vec![];
        if matches!(action, "down" | "click") { v.push(mouse(down, 0, 0, 0)); }
        if matches!(action, "up" | "click") { v.push(mouse(up, 0, 0, 0)); }
        send(&v)
    }

    pub fn key(name: &str, mods: &[String]) -> bool {
        let Some(vk) = super::vk(name) else { return false };
        let held: Vec<u16> = mods.iter().filter_map(|m| match m.as_str() {
            "ctrl" => Some(VK_CONTROL), "alt" => Some(VK_MENU), "shift" => Some(VK_SHIFT), "super" => Some(VK_LWIN), _ => None,
        }).collect();
        let ext = |v: u16| if super::extended(v) { KEYEVENTF_EXTENDEDKEY } else { 0 };
        let mut v: Vec<INPUT> = held.iter().map(|m| kbd(*m, 0, 0)).collect();
        v.push(kbd(vk, 0, ext(vk)));
        v.push(kbd(vk, 0, ext(vk) | KEYEVENTF_KEYUP));
        v.extend(held.iter().rev().map(|m| kbd(*m, 0, KEYEVENTF_KEYUP)));
        send(&v)
    }

    /// Any text in any script: Windows types Unicode directly, no keyboard layout involved.
    pub fn text(s: &str) -> bool {
        let mut v = vec![];
        for u in s.encode_utf16() {
            if u == '\n' as u16 {
                v.push(kbd(VK_RETURN, 0, 0));
                v.push(kbd(VK_RETURN, 0, KEYEVENTF_KEYUP));
            } else {
                v.push(kbd(0, u, KEYEVENTF_UNICODE));
                v.push(kbd(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP));
            }
        }
        v.is_empty() || send(&v)
    }
}

#[cfg(not(windows))]
mod imp {
    pub fn move_by(_: i32, _: i32) -> bool { false }
    pub fn scroll(_: i32, _: i32) -> bool { false }
    pub fn button(_: &str, _: &str) -> bool { false }
    pub fn key(_: &str, _: &[String]) -> bool { false }
    pub fn text(_: &str) -> bool { false }
}

pub use imp::*;

/// Phone key name -> Windows virtual-key code.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn vk(name: &str) -> Option<u16> {
    let n = name.trim_start_matches("KEY_").to_uppercase();
    let b = n.as_bytes();
    if b.len() == 1 && (b[0].is_ascii_uppercase() || b[0].is_ascii_digit()) {
        return Some(b[0] as u16); // VK_A..VK_Z, VK_0..VK_9 are the ASCII codes
    }
    if let Some(f) = n.strip_prefix('F').and_then(|f| f.parse::<u16>().ok()).filter(|f| (1..=24).contains(f)) {
        return Some(0x6F + f); // VK_F1 = 0x70
    }
    Some(match n.as_str() {
        "ENTER" | "KPENTER" => 0x0D, "ESC" => 0x1B, "TAB" => 0x09, "BACKSPACE" => 0x08, "SPACE" => 0x20,
        "DELETE" => 0x2E, "INSERT" => 0x2D, "HOME" => 0x24, "END" => 0x23, "PAGEUP" => 0x21, "PAGEDOWN" => 0x22,
        "UP" => 0x26, "DOWN" => 0x28, "LEFT" => 0x25, "RIGHT" => 0x27,
        "LEFTCTRL" | "RIGHTCTRL" => 0x11, "LEFTALT" | "RIGHTALT" => 0x12, "LEFTSHIFT" | "RIGHTSHIFT" => 0x10,
        "LEFTMETA" | "RIGHTMETA" => 0x5B, "CAPSLOCK" => 0x14, "PRINT" | "SYSRQ" => 0x2C,
        "MUTE" => 0xAD, "VOLUMEDOWN" => 0xAE, "VOLUMEUP" => 0xAF,
        "NEXTSONG" => 0xB0, "PREVIOUSSONG" => 0xB1, "PLAYPAUSE" => 0xB3, "STOPCD" => 0xB2,
        "MINUS" => 0xBD, "EQUAL" => 0xBB, "COMMA" => 0xBC, "DOT" => 0xBE, "SLASH" => 0xBF, "SEMICOLON" => 0xBA,
        "APOSTROPHE" => 0xDE, "GRAVE" => 0xC0, "LEFTBRACE" => 0xDB, "RIGHTBRACE" => 0xDD, "BACKSLASH" => 0xDC,
        _ => return None,
    })
}

/// Keys Windows wants flagged as "extended" (arrows, Home/End, Delete…), or they act as the numpad's.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn extended(vk: u16) -> bool {
    matches!(vk, 0x21..=0x28 | 0x2D | 0x2E | 0x5B | 0x2C)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys() {
        assert_eq!(vk("a"), Some(0x41));
        assert_eq!(vk("KEY_ENTER"), Some(0x0D));
        assert_eq!(vk("F5"), Some(0x74));
        assert_eq!(vk("F25"), None);
        assert_eq!(vk("nope"), None);
        assert!(extended(0x26) && !extended(0x41));
    }
}

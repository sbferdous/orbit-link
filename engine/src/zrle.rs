//! ZRLE, the screen format the phone's viewer reads: 64x64 tiles, few colours packed tight, then zlib.

fn put(out: &mut Vec<u8>, p: u32) {
    out.extend_from_slice(&[p as u8, (p >> 8) as u8, (p >> 16) as u8]); // B, G, R
}

/// One tile (w x h, at most 64) of 0x00RRGGBB pixels.
pub fn tile(px: &[u32], stride: usize, w: usize, h: usize, out: &mut Vec<u8>) {
    let mut pal: Vec<u32> = Vec::with_capacity(17);
    let mut runs = 0usize;
    let mut last = None;
    for y in 0..h {
        for &p in &px[y * stride..y * stride + w] {
            let p = p & 0xff_ffff;
            if last != Some(p) {
                runs += 1;
                last = Some(p);
                if pal.len() <= 16 && !pal.contains(&p) { pal.push(p) }
            }
        }
    }
    let n = pal.len();
    if n == 1 {
        out.push(1);
        return put(out, pal[0]);
    }
    if n <= 16 {
        let bits = if n == 2 { 1 } else if n <= 4 { 2 } else { 4 };
        out.push(n as u8);
        pal.iter().for_each(|p| put(out, *p));
        for y in 0..h {
            let (mut b, mut left) = (0u8, 8);
            for &p in &px[y * stride..y * stride + w] {
                left -= bits;
                b |= (pal.iter().position(|q| *q == p & 0xff_ffff).unwrap() as u8) << left;
                if left == 0 { out.push(b); b = 0; left = 8; }
            }
            if left < 8 { out.push(b) }
        }
        return;
    }
    if runs * 4 < w * h * 3 { // long stretches of one colour
        out.push(128);
        let (mut cur, mut len) = (px[0] & 0xff_ffff, 0usize);
        let flush = |c: u32, mut l: usize, out: &mut Vec<u8>| { put(out, c); l -= 1; while l >= 255 { out.push(255); l -= 255; } out.push(l as u8); };
        for y in 0..h {
            for &p in &px[y * stride..y * stride + w] {
                let p = p & 0xff_ffff;
                if p == cur { len += 1 } else { flush(cur, len, out); cur = p; len = 1; }
            }
        }
        return flush(cur, len, out);
    }
    out.push(0);
    for y in 0..h { px[y * stride..y * stride + w].iter().for_each(|p| put(out, *p)) }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The phone's reader (Rfb.kt, ZrleTiles), one tile.
    fn read(d: &[u8], w: usize, h: usize) -> (Vec<u32>, usize) {
        let mut i = 0;
        let mut u8_ = || { i += 1; d[i - 1] };
        macro_rules! c { () => {{ let (b, g, r) = (u8_(), u8_(), u8_()); (r as u32) << 16 | (g as u32) << 8 | b as u32 }} }
        let mut px = vec![];
        match u8_() {
            0 => for _ in 0..w * h { px.push(c!()) },
            1 => px = vec![c!(); w * h],
            n @ 2..=16 => {
                let pal: Vec<u32> = (0..n).map(|_| c!()).collect();
                let bits = if n == 2 { 1 } else if n <= 4 { 2 } else { 4 };
                for _ in 0..h {
                    let (mut b, mut left) = (0u8, 0);
                    for _ in 0..w { if left == 0 { b = u8_(); left = 8 } left -= bits; px.push(pal[(b >> left) as usize & ((1 << bits) - 1)]) }
                }
            }
            128 => while px.len() < w * h { let p = c!(); let mut n = 1; loop { let b = u8_(); n += b as usize; if b != 255 { break } } px.extend(std::iter::repeat_n(p, n)) },
            x => panic!("{x}"),
        }
        (px, i)
    }

    #[test]
    fn every_kind_of_tile_reads_back() {
        let kinds: [(&str, Box<dyn Fn(usize) -> u32>, u8); 6] = [
            ("one colour", Box::new(|_| 0x123456), 1), ("two", Box::new(|i| if i % 3 == 0 { 0 } else { 0xffffff }), 2),
            ("four", Box::new(|i| (i % 4) as u32 * 0x111111), 4), ("sixteen", Box::new(|i| (i % 16) as u32 * 0x0f0f0f), 16),
            ("bands", Box::new(|i| (i / 40) as u32 * 0x010203), 128), ("noise", Box::new(|i| (i as u32).wrapping_mul(2654435761) >> 8), 0)];
        for (name, f, first) in kinds {
            for (w, h) in [(64, 64), (17, 5)] {
                let px: Vec<u32> = (0..w * h).map(&f).collect();
                let mut out = vec![];
                tile(&px, w, w, h, &mut out);
                if w == 64 { assert_eq!(out[0], first, "{name}"); }
                assert_eq!(read(&out, w, h), (px, out.len()), "{name} {w}x{h}");
            }
        }
    }

    #[test]
    fn long_runs() {
        let mut px = vec![7u32; 64 * 64];
        for i in 0..20 { px[i] = i as u32 + 100; }
        let mut out = vec![];
        tile(&px, 64, 64, 64, &mut out);
        assert_eq!((out[0], read(&out, 64, 64).0), (128, px));
    }
}

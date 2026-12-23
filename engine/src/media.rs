//! What's playing, from any app that tells Windows (Spotify, browsers, players): the same thing the volume pop-up shows.
use crate::{Res, Why};
use base64::Engine;
use serde_json::json;
use windows::Media::Control::*;
use windows::Storage::Streams::{Buffer, DataReader, InputStreamOptions};

type Session = GlobalSystemMediaTransportControlsSession;
use GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status;

fn sessions() -> windows::core::Result<Vec<Session>> {
    let m = GlobalSystemMediaTransportControlsSessionManager::RequestAsync()?.get()?;
    let mut v: Vec<Session> = m.GetSessions()?.into_iter().collect();
    // the one that plays first, then the one Windows calls current
    let cur = m.GetCurrentSession().ok().and_then(|s| s.SourceAppUserModelId().ok());
    v.sort_by_key(|s| {
        let plays = s.GetPlaybackInfo().and_then(|p| p.PlaybackStatus()).map(|p| p == Status::Playing).unwrap_or(false);
        (!plays, s.SourceAppUserModelId().ok() != cur)
    });
    Ok(v)
}

fn find(player: &str) -> Result<Session, String> {
    sessions().why()?.into_iter().find(|s| player.is_empty() || s.SourceAppUserModelId().map(|a| a == player).unwrap_or(false)).ok_or("That player closed".into())
}

const TICKS: i64 = 10_000; // Windows counts in 100 ns

pub fn now() -> Res {
    for s in sessions().why()? {
        let Ok(p) = s.TryGetMediaPropertiesAsync().and_then(|a| a.get()) else { continue };
        let title = p.Title().map(|t| t.to_string()).unwrap_or_default();
        if title.is_empty() { continue }
        let info = s.GetPlaybackInfo().why()?;
        let playing = info.PlaybackStatus().map(|x| x == Status::Playing).unwrap_or(false);
        let t = s.GetTimelineProperties().why()?;
        let ms = |x: windows::core::Result<windows::Foundation::TimeSpan>| x.map(|d| d.Duration / TICKS).unwrap_or(0);
        let start = ms(t.StartTime());
        let mut pos = ms(t.Position()) - start;
        let len = ms(t.EndTime()) - start;
        if playing { // the app reports its place now and then: count on from there
            if let Ok(at) = t.LastUpdatedTime() {
                let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0);
                let then = at.UniversalTime / TICKS - 11_644_473_600_000;
                if then > 0 && now > then && now - then < 86_400_000 { pos += now - then; }
            }
        }
        return Ok(json!({"media": {
            "player": s.SourceAppUserModelId().map(|a| a.to_string()).unwrap_or_default(), "status": if playing { "Playing" } else { "Paused" },
            "title": title, "artist": p.Artist().map(|a| a.to_string()).unwrap_or_default(), "album": p.AlbumTitle().map(|a| a.to_string()).unwrap_or_default(),
            "pos": if len > 0 { pos.clamp(0, len) } else { pos.max(0) }, "len": len.max(0), "cover": p.Thumbnail().is_ok(),
            "seek": info.Controls().and_then(|c| c.IsPlaybackPositionEnabled()).unwrap_or(false)}}));
    }
    Ok(json!({"media": null}))
}

pub fn act(player: &str, a: &str, ms: i64) -> Res {
    let s = find(player)?;
    let r = match a {
        "PlayPause" => s.TryTogglePlayPauseAsync(),
        "Next" => s.TrySkipNextAsync(),
        "Previous" => s.TrySkipPreviousAsync(),
        "seek" => s.TryChangePlaybackPositionAsync(ms * TICKS),
        _ => return Err("unknown action".into()),
    };
    Ok(json!({"ok": r.and_then(|x| x.get()).why()?}))
}

/// The cover as the app gave it (JPEG or PNG).
pub fn art(player: &str) -> Res {
    let read = || -> windows::core::Result<Vec<u8>> {
        let s = find(player).map_err(|_| windows::core::Error::empty())?;
        let st = s.TryGetMediaPropertiesAsync()?.get()?.Thumbnail()?.OpenReadAsync()?.get()?;
        let n = st.Size()?.min(8 << 20) as u32;
        let b = st.ReadAsync(&Buffer::Create(n)?, n, InputStreamOptions::None)?.get()?;
        let r = DataReader::FromBuffer(&b)?;
        let mut v = vec![0u8; r.UnconsumedBufferLength()? as usize];
        r.ReadBytes(&mut v)?;
        Ok(v)
    };
    Ok(json!({"data": base64::engine::general_purpose::STANDARD.encode(read().why()?)}))
}

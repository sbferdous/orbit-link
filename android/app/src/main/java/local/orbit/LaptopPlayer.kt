package local.orbit

import android.content.Context
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutLinearInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionOnScreen
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.window.DialogWindowProvider
import kotlinx.coroutines.launch
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.Lyrics
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.LongState
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.key
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import kotlinx.coroutines.Dispatchers
import okhttp3.HttpUrl.Companion.toHttpUrl
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import kotlin.math.sin

/**
 * Song words from LRCLIB (lrclib.net, free, no account), the same source the computer's player uses
 * (desktop/player.py). Asked only after the user says yes; answers are kept on the phone so a song is asked once.
 */
object Lyrics {
    class Found(val synced: List<Pair<Long, String>>, val plain: String, val instrumental: Boolean)

    var sample: Found? = null  // demo mode's made-up song

    private val http by lazy { okhttp3.OkHttpClient.Builder().callTimeout(java.time.Duration.ofSeconds(4)).build() }
    private const val UA = "Orbit Link (https://github.com/sbferdous/orbit-link)"

    /** "[01:02.50] words" lines → (milliseconds, words), in order; lines with several times repeat. */
    fun parse(lrc: String): List<Pair<Long, String>> {
        val tag = Regex("\\[(\\d+):(\\d{1,2})(?:[.:](\\d{1,3}))?]")
        return lrc.lineSequence().flatMap { line ->
            val times = tag.findAll(line).toList()
            val words = line.substring(times.lastOrNull()?.range?.last?.plus(1) ?: 0).trim()
            times.map { m ->
                val frac = m.groupValues[3]
                m.groupValues[1].toLong() * 60_000 + m.groupValues[2].toLong() * 1000 +
                    (if (frac.isEmpty()) 0 else frac.padEnd(3, '0').toLong()) to words
            }
        }.sortedBy { it.first }.toList()
    }

    /** The line being sung at `ms`, or -1 before the first. */
    fun lineAt(lines: List<Pair<Long, String>>, ms: Long): Int {
        var lo = 0; var hi = lines.size
        while (lo < hi) { val mid = (lo + hi) / 2; if (lines[mid].first <= ms) lo = mid + 1 else hi = mid }
        return lo - 1
    }

    suspend fun lookup(ctx: Context, artist: String, title: String, album: String, durMs: Long): Found? = withContext(Dispatchers.IO) {
        if (title.isBlank()) return@withContext null
        val key = MessageDigest.getInstance("SHA-1").digest("$artist\n$title\n$album".lowercase().toByteArray())
            .joinToString("") { "%02x".format(it) }
        val file = File(ctx.cacheDir, "lyrics/$key.json")
        val cached = runCatching { JSONObject(file.readText()) }.getOrNull()
        val j = if (cached != null && (cached.length() > 1 || System.currentTimeMillis() - file.lastModified() < 86_400_000)) cached
        else fetch(artist, title, album, durMs)?.also { file.parentFile?.mkdirs(); file.writeText(it.toString()) }
        j?.takeIf { it.length() > 1 }?.let {
            Found(parse(it.optString("syncedLyrics")), it.optString("plainLyrics"), it.optBoolean("instrumental"))
        }
    }

    /** The record, an empty object when LRCLIB has none (kept a day), or null when it couldn't be asked. */
    private fun fetch(artist: String, title: String, album: String, durMs: Long): JSONObject? = runCatching {
        fun get(url: okhttp3.HttpUrl) = http.newCall(okhttp3.Request.Builder().url(url).header("User-Agent", UA).build()).execute()
        val base = "https://lrclib.net/api/".toHttpUrl()
        val exact = base.newBuilder().addPathSegment("get").addQueryParameter("track_name", title)
            .addQueryParameter("artist_name", artist).apply {
                if (album.isNotBlank()) addQueryParameter("album_name", album)
                if (durMs > 0) addQueryParameter("duration", "${durMs / 1000}")
            }.build()
        get(exact).use { r ->
            if (r.isSuccessful) return@runCatching JSONObject(r.body?.string().orEmpty())
            if (r.code != 404) return@runCatching null
        }
        val search = base.newBuilder().addPathSegment("search").addQueryParameter("track_name", title)
            .addQueryParameter("artist_name", artist).build()
        get(search).use { r ->
            if (!r.isSuccessful) return@runCatching null
            val a = org.json.JSONArray(r.body?.string().orEmpty())
            (0 until a.length()).map { a.getJSONObject(it) }
                .firstOrNull { durMs <= 0 || kotlin.math.abs(it.optDouble("duration") * 1000 - durMs) < 4000 } ?: JSONObject()
        }
    }.getOrNull()
}

/** When each of the computer's readings was first looked at: every card counts a song on from the same moment. */
private val seen = java.util.WeakHashMap<JSONObject, Long>()  // (main thread only; a JSONObject is only equal to itself)
private fun arrived(m: JSONObject) = seen.getOrPut(m) { System.currentTimeMillis() }

/** Shows a change before the computer's next status says so (every 2 s), on every card at once. Marked, so the load
 *  graph doesn't count the reading twice. */
internal fun assume(change: (JSONObject) -> Unit) {
    if (Demo.on) return  // the made-up laptop answers at once by itself
    OrbitLink.stats.value = OrbitLink.stats.value?.let { old ->
        JSONObject(old.toString()).also(change).put("assumed", true).also { new ->
            val m = old.optJSONObject("media")
            val n = new.optJSONObject("media")
            if (m != null && n != null && m.toString() == n.toString()) seen[n] = arrived(m)  // the same song, the same moment
        }
    }
}

/** A button for the computer's player: sent, and shown without waiting. */
internal fun mediaDo(player: String, a: String, ms: Long = 0) {
    val before = OrbitLink.stats.value?.optJSONObject("media")
    val playing = before?.optString("status") == "Playing"
    val at = if (before == null) 0L else before.optLong("pos") + if (playing) System.currentTimeMillis() - arrived(before) else 0L
    OrbitLink.send(JSONObject().put("t", "media").put("player", player).put("a", a).apply { if (a == "seek") put("ms", ms) })
    if (a == "PlayPause" || a == "seek") assume { st ->
        st.optJSONObject("media")?.apply {
            put("pos", if (a == "seek") ms else at)
            if (a == "PlayPause") put("status", if (playing) "Paused" else "Playing")
        }
    }
}

/** What's playing on the computer: where it is now (its own state, so only what reads it redraws) and its words. */
class Song(val has: Boolean, val playing: Boolean, val len: Long, val now: androidx.compose.runtime.LongState,
           val found: Lyrics.Found?, val looking: Boolean, val allowed: Boolean, val allow: (Boolean) -> Unit)

private var wordsAsked by mutableStateOf<Boolean?>(null)  // one answer for every card and the player

@Composable
fun rememberSong(m: JSONObject?): Song {
    val ctx = LocalContext.current
    val prefs = remember { ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE) }
    val allowed = wordsAsked ?: (prefs.getBoolean("lyrics", false) || Lyrics.sample != null)
    val link by OrbitLink.state.collectAsState()
    val has = m != null && m.optString("title").isNotEmpty()
    val playing = m?.optString("status") == "Playing" && link == LinkState.Online  // a lost computer's song doesn't run on
    val len = m?.optLong("len") ?: 0L
    // where the song is now: the computer says where it was when it last sent, the phone counts on from there
    val got = remember(m) { m?.let(::arrived) ?: 0L }
    val now = remember { mutableLongStateOf(0L) }
    LaunchedEffect(m, playing) {
        do {
            now.longValue = ((m?.optLong("pos") ?: 0L) + if (playing) System.currentTimeMillis() - got else 0L).coerceIn(0L, maxOf(len, 0L))
            kotlinx.coroutines.delay(100)
        } while (playing)
    }
    val song = if (has) listOf(m!!.optString("artist"), m.optString("title"), m.optString("album")) else emptyList()
    // words belong to one song: the next one starts blank, never with the last one's words
    var found by remember(song, allowed) { mutableStateOf(Lyrics.sample) }
    var looking by remember(song, allowed) { mutableStateOf(allowed && song.isNotEmpty() && Lyrics.sample == null) }  // not "none found" before asking
    LaunchedEffect(song, allowed) {
        if (!allowed || song.isEmpty() || found != null) return@LaunchedEffect
        looking = true
        found = Lyrics.lookup(ctx, song[0], song[1], song[2], len)
        looking = false
    }
    return Song(has, playing, len, now, found, looking, allowed) { wordsAsked = it; prefs.edit().putBoolean("lyrics", it).apply() }
}

private val covers = android.util.LruCache<String, android.graphics.Bitmap>(8)

/** The computer's cover for what's playing. */
@Composable
fun rememberArt(m: JSONObject?): android.graphics.Bitmap? {
    val id = m?.optString("art").orEmpty()
    // a state per cover: an answer that arrives after the song changed lands in the old one, not on the new song
    var art by remember(id) { mutableStateOf(if (id.isEmpty()) null else covers.get(id)) }
    LaunchedEffect(id) {
        if (id.isNotEmpty()) OrbitLink.request(JSONObject().put("t", "lapart").put("art", id)) { r ->
            val d = r.optString("data")
            if (d.isNotEmpty()) android.util.Base64.decode(d, android.util.Base64.NO_WRAP)
                .let { android.graphics.BitmapFactory.decodeByteArray(it, 0, it.size) }?.let { covers.put(id, it); art = it }
        }
    }
    return art
}

/** The computer's music, full screen: big cover, controls, the song's words in time, and moving bars.
 *  It grows out of the card it was opened from (from: where that card sits) and shrinks back into it. */
@Composable
fun LaptopPlayer(m: JSONObject?, art: android.graphics.Bitmap?, from: Rect, act: (String, Long) -> Unit, close: () -> Unit) {
    val grow = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val shut: () -> Unit = { scope.launch { grow.animateTo(0f, tween(220, easing = FastOutLinearInEasing)); close() } }
    Dialog(shut, DialogProperties(usePlatformDefaultWidth = false)) {
        // ours, not the system's pop and dimming: the dimming below follows the player as it grows
        (LocalView.current.parent as? DialogWindowProvider)?.window?.run { setWindowAnimations(0); setDimAmount(0f) }
        LaunchedEffect(Unit) { grow.animateTo(1f, spring(dampingRatio = 1f, stiffness = 380f)) }
        val s = rememberSong(m)
        val (has, playing, len) = Triple(s.has, s.playing, s.len)
        val (found, looking, allowed) = Triple(s.found, s.looking, s.allowed)
        val song = if (has) listOf(m!!.optString("artist"), m.optString("title"), m.optString("album")) else emptyList()
        var origin by remember { mutableStateOf(Offset.Zero) }  // where this full-screen window starts on the screen
        Box(Modifier.fillMaxSize().drawBehind { drawRect(androidx.compose.ui.graphics.Color.Black, alpha = 0.4f * grow.value) }) {
        Column(Modifier.fillMaxSize().onGloballyPositioned { origin = it.positionOnScreen() }.graphicsLayer {
            val p = grow.value
            val full = Rect(Offset.Zero, size)
            // seen through a window that starts as the card and grows to the whole screen
            val r = if (from.width > 0f) androidx.compose.ui.geometry.lerp(from.translate(-origin), full, p) else full
            val corner = CornerRadius((1 - p) * 24.dp.toPx())
            alpha = (p * 3f).coerceIn(0f, 1f)
            shape = object : Shape {
                override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density) =
                    Outline.Rounded(RoundRect(r, corner))
            }
            clip = true
        }.background(Orbit.Navy).statusBarsPadding().navigationBarsPadding().padding(horizontal = 20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = shut) { Icon(Icons.Rounded.KeyboardArrowDown, "Close the player") }
                Text("On the computer", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                val haptic = rememberHaptic()
                IconButton(onClick = { haptic.performHapticFeedback(if (allowed) HapticFeedbackType.ToggleOff else HapticFeedbackType.ToggleOn); s.allow(!allowed) }) {
                    Icon(Icons.Rounded.Lyrics, if (allowed) "Hide the words" else "Show the words", tint = if (allowed) Orbit.Violet else Orbit.Dim)
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 8.dp)) {
                Box(Modifier.size(96.dp).clip(RoundedCornerShape(16.dp)).background(Orbit.SurfaceHigh), contentAlignment = Alignment.Center) {
                    if (art != null) Image(art.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                    else Icon(Icons.Rounded.MusicNote, null, tint = Orbit.Dim, modifier = Modifier.size(36.dp))
                }
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    Text(if (has) m!!.optString("title") else "Nothing playing", style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(song.getOrNull(0).orEmpty().ifEmpty { "Play something on the computer" } +
                        song.getOrNull(2)?.takeIf { it.isNotEmpty() }?.let { " · $it" }.orEmpty(),
                        color = Orbit.Dim, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            Box(Modifier.weight(1f).fillMaxWidth().padding(vertical = 12.dp)) {
                val f = found
                when {
                    !allowed -> Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text("See the words as the song plays?", style = MaterialTheme.typography.titleMedium)
                        Text("Orbit asks lrclib.net for them, sending only the song's name, artist and album.",
                            color = Orbit.Dim, modifier = Modifier.padding(vertical = 8.dp))
                        TextButton(onClick = { s.allow(true) }) { Text("Show the words") }
                    }
                    f != null && f.synced.isNotEmpty() -> key(f) { SyncedLines(f.synced, s.now) { ms -> act("seek", ms) } }
                    f != null && f.plain.isNotBlank() -> key(f) { Text(f.plain, color = Orbit.Text,
                        modifier = Modifier.align(Alignment.TopStart).verticalScroll(rememberScrollState())) }
                    else -> Text(when {
                        !has -> ""
                        looking -> "Looking for the words…"
                        f?.instrumental == true -> "No words: it's instrumental"
                        else -> "No words found for this song"
                    }, color = Orbit.Dim, modifier = Modifier.align(Alignment.Center))
                }
                if (allowed && f != null) Text("Words from LRCLIB", color = Orbit.Dim, fontSize = 11.sp, modifier = Modifier.align(Alignment.BottomEnd))
            }
            if (len > 0) SeekRow(s.now, len, m?.optBoolean("seek") == true, act)
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { act("Previous", 0) }, enabled = has) { Icon(Icons.Rounded.SkipPrevious, "Previous", Modifier.size(32.dp)) }
                Spacer(Modifier.width(20.dp))
                Box(Modifier.size(64.dp).clip(CircleShape).background(if (has) Orbit.Text else Orbit.SurfaceHigh)
                    .clickable(enabled = has, onClickLabel = "Play or pause") { act("PlayPause", 0) }, contentAlignment = Alignment.Center) {
                    Icon(if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play or pause",
                        tint = if (has) Orbit.Navy else Orbit.Dim, modifier = Modifier.size(32.dp))
                }
                Spacer(Modifier.width(20.dp))
                IconButton(onClick = { act("Next", 0) }, enabled = has) { Icon(Icons.Rounded.SkipNext, "Next", Modifier.size(32.dp)) }
            }
            MovingBars(playing, Modifier.fillMaxWidth().height(56.dp).padding(bottom = 8.dp))
        }
        }
    }
}

@Composable
private fun SeekRow(now: LongState, len: Long, can: Boolean, act: (String, Long) -> Unit) {
    var drag by remember { mutableStateOf<Float?>(null) }
    val pos = drag ?: (now.longValue.toFloat() / len).coerceIn(0f, 1f)
    val haptic = rememberHaptic()
    Slider(pos, { drag = it }, enabled = can, modifier = Modifier.height(30.dp),
        onValueChangeFinished = { drag?.let { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); act("seek", (it * len).toLong()) }; drag = null },
        colors = SliderDefaults.colors(thumbColor = Orbit.Text, activeTrackColor = Orbit.Text, inactiveTrackColor = Orbit.Line))
    Row {
        Text(clockText(pos * len), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim, modifier = Modifier.weight(1f))
        Text(clockText(len.toFloat()), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim)
    }
}

private fun clockText(ms: Float): String { val s = (ms / 1000).toInt(); return "%d:%02d".format(s / 60, s % 60) }

/** The words, the line being sung lit and kept a third of the way down; tap a line to jump there. */
@Composable
private fun SyncedLines(lines: List<Pair<Long, String>>, now: LongState, seek: (Long) -> Unit) {
    val cur by remember(lines) { derivedStateOf { Lyrics.lineAt(lines, now.longValue + 250) } }
    val list = rememberLazyListState()
    val haptic = rememberHaptic()
    LaunchedEffect(cur) { if (cur >= 0) list.animateScrollToItem(maxOf(0, cur - 2)) }
    LazyColumn(state = list, verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxSize()) {
        itemsIndexed(lines) { i, (ms, words) ->
            val a by animateFloatAsState(if (i == cur) 1f else if (i < cur) .35f else .55f, label = "line")
            Text(words.ifEmpty { "♪" }, fontSize = 24.sp, fontWeight = FontWeight.SemiBold, lineHeight = 30.sp,
                color = Orbit.Text.copy(alpha = a), modifier = Modifier.fillMaxWidth().clickable(onClickLabel = "Play from here") { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); seek(ms) })
        }
    }
}

/** Calm bars that move while the music plays: the computer's sound levels don't reach the phone. */
@Composable
private fun MovingBars(playing: Boolean, modifier: Modifier) {
    var t by remember { mutableStateOf(0f) }
    val level by animateFloatAsState(if (playing) 1f else .08f, label = "bars")
    LaunchedEffect(playing) {
        val start = withFrameNanos { it }
        val from = t
        while (playing) withFrameNanos { t = from + (it - start) / 1e9f }
    }
    val color = Orbit.Indigo
    Canvas(modifier) {
        val n = 32
        val gap = 4.dp.toPx()
        val w = (size.width - gap * (n - 1)) / n
        for (i in 0 until n) {
            val v = (0.95f - i / n.toFloat() * 0.6f) * (0.35f + 0.65f * (0.5f + 0.5f * sin(t * 2.3f + i * 0.47f)) *
                (0.5f + 0.5f * sin(t * 1.1f - i * 0.23f + sin(t * 0.7f))))
            val h = maxOf(2f, v * level * size.height)
            drawRoundRect(color, Offset(i * (w + gap), size.height - h), Size(w, h), CornerRadius(minOf(3.dp.toPx(), w / 2)))
        }
    }
}

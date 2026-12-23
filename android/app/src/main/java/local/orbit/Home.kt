package local.orbit

import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.VisibilityThreshold
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.animateIntOffsetAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandHorizontally
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.shrinkHorizontally
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.StickyNote2
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Balance
import androidx.compose.material.icons.rounded.BatteryStd
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.BrightnessMedium
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Coffee
import androidx.compose.material.icons.rounded.Dock
import androidx.compose.material.icons.rounded.Draw
import androidx.compose.material.icons.rounded.Eco
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Gesture
import androidx.compose.material.icons.rounded.Headphones
import androidx.compose.material.icons.rounded.DesktopWindows
import androidx.compose.material.icons.rounded.Power
import androidx.compose.material.icons.rounded.Laptop
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material.icons.rounded.Monitor
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.ScreenShare
import androidx.compose.material.icons.rounded.Screenshot
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.Speaker
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material.icons.rounded.VolumeOff
import androidx.compose.material.icons.rounded.WifiTethering
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.layout.positionOnScreen
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.unit.toSize
import androidx.compose.ui.zIndex
import androidx.core.content.edit
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.roundToInt

/** Small print on Home: from the text colour, so it stays readable on any background colour. */
private val soft get() = Orbit.Text.copy(alpha = .66f)

/** Colours for Home's background, or null for plain. */
@Composable
fun homeWash(): List<Color>? {
    val stats by OrbitLink.stats.collectAsState()
    val wall by OrbitLink.lapWall.collectAsState()
    return rememberWash(when (Orbit.wash) {
        "music" -> rememberArt(stats?.optJSONObject("media")) ?: wall  // nothing playing: the wallpaper's colours until something is
        "wallpaper" -> wall
        else -> null
    })
}

/** The top of every page: this computer, the others, the other phones, add one; settings. */
@Composable
fun DeviceBar(state: LinkState, goHome: () -> Unit, onSettings: () -> Unit) {
    val name by OrbitLink.laptopName.collectAsState()
    val others by OrbitLink.computers.collectAsState()
    var adding by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().drawWithContent {
        drawContent()
        if (drawerUp.floatValue > 0f) drawRect(Color.Black.copy(alpha = shadeAlpha() * drawerUp.floatValue.coerceIn(0f, 1f)))
    }.statusBarsPadding().padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(4.dp),
            verticalAlignment = Alignment.CenterVertically) {
            val st by OrbitLink.stats.collectAsState()
            DeviceChip(if (isPc(st)) Icons.Rounded.DesktopWindows else Icons.Rounded.Laptop, name.ifEmpty { "Computer" }, true, when (state) {
                LinkState.Online -> null
                LinkState.Connecting -> "Connecting…"
                else -> "Offline"
            }, goHome)
            for (c in others) DeviceChip(Icons.Rounded.Laptop, c.optString("name").ifEmpty { "Computer" }, false, null) {
                OrbitLink.switchTo(c.optString("fp")); OrbitLink.toast.value = "Switching to ${c.optString("name").ifEmpty { "the other computer" }}"
            }
            OtherPhones(compact = true)
            IconButton(onClick = { adding = true }) { Icon(Icons.Rounded.Add, "Add a phone or tablet", tint = Orbit.Text.copy(alpha = .65f)) }
        }
        IconButton(onClick = onSettings) { Icon(Icons.Rounded.Settings, "Settings", tint = Orbit.Text.copy(alpha = .65f)) }
    }
    if (adding) PairDeviceSheet { adding = false }
}

@Composable
private fun DeviceChip(icon: ImageVector, name: String, on: Boolean, status: String?, tap: () -> Unit) {
    val haptic = rememberHaptic()
    Row(Modifier.height(42.dp).clip(RoundedCornerShape(14.dp)).background(if (on) Orbit.Text.copy(alpha = .11f) else Color.Transparent)
        .clickable { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); tap() }.semantics { selected = on }.padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = if (on) Orbit.Violet else Orbit.Text.copy(alpha = .65f), modifier = Modifier.size(19.dp))
        Spacer(Modifier.width(9.dp))
        Text(name, color = Orbit.Text.copy(alpha = if (on) 1f else .7f), style = MaterialTheme.typography.labelLarge, maxLines = 1)
        if (status != null) Text(status, Modifier.padding(start = 8.dp), color = if (status == "Offline") Orbit.Bad else Orbit.Text.copy(alpha = .65f),
            style = MaterialTheme.typography.labelMedium, maxLines = 1)
    }
}

/** How far Home's drawer is open: the device bar dims with the rest. */
val drawerUp = mutableFloatStateOf(0f)

/** The last minute of the laptop's processor and memory (percent), kept while Home is open so the graph is there at once. */
internal val load = mutableStateListOf<Pair<Float, Float>>()
internal fun logLoad(cpu: Float, ram: Float) { load += cpu to ram; while (load.size > 32) load.removeAt(0) }

/** Adds each new reading to the graph; whoever is on screen (Home, Desk mode) calls it. */
@Composable
internal fun LogLoad() {
    val st by OrbitLink.stats.collectAsState()  // read here, so a new reading redraws nothing else
    LaunchedEffect(st) {
        st?.takeIf { !Demo.on && !it.has("assumed") }?.let { logLoad(it.optInt("cpu").toFloat(), it.optJSONObject("mem")?.optInt("pct")?.toFloat() ?: 0f) }
    }
}

private class Panel(val icon: ImageVector, val label: String)
private const val BATTERY = 0
private const val MUSIC = 2

/**
 * Home on one screen: the laptop, a dock that picks what the big panel shows, and a drawer of shortcuts. The volume bar is
 * here only while something plays; when it's quiet it lives in Controls and the panel takes the room.
 */
@Composable
fun DashboardScreen(openMonitor: () -> Unit, openScreen: () -> Unit) {
    val s by OrbitLink.stats.collectAsState()
    val st = s
    if (st == null) {
        Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            CircularProgressIndicator(color = Orbit.Violet)
            Spacer(Modifier.height(12.dp))
            Text("Waiting for the computer…", color = soft)
        }
        return
    }
    LogLoad()
    val media = st.optJSONObject("media")
    val playing = media?.optString("status") == "Playing"
    var loud by remember { mutableStateOf(playing) }  // a short pause doesn't make the bar jump away
    LaunchedEffect(playing) { if (playing) loud = true else { delay(4000); loud = false } }
    var chosen by rememberSaveable { mutableIntStateOf(-1) }  // until a panel is picked: the music while it plays, else the battery
    val panel = if (chosen >= 0) chosen else if (loud) MUSIC else BATTERY
    val bat = st.optJSONObject("battery")
    val open = OrbitLink.notes.collectAsState().value.count { !it.optBoolean("done") }
    val dock = listOf(Panel(if (bat == null) Icons.Rounded.Power else Icons.Rounded.BatteryStd, bat?.let { "${it.optInt("pct")}%" } ?: "Power"), Panel(Icons.Rounded.Memory, "System"),
        Panel(Icons.Rounded.MusicNote, "Music"), Panel(Icons.Rounded.Tune, "Controls"),
        Panel(Icons.AutoMirrored.Rounded.StickyNote2, if (open > 0) "Notes · $open" else "Notes"))
    val wash = homeWash()
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val short = maxHeight < 560.dp  // a small phone: a smaller laptop, and the volume stays in Controls
        val wide = maxWidth > maxHeight  // held sideways, or a tablet: the computer beside the panel
        val peek = if (wide && maxHeight < 480.dp) 30.dp else PEEK
        val panels: @Composable (Modifier) -> Unit = { size ->
            PanelHost(panel, dock.size, bare = panel == MUSIC && Orbit.wash == "music" && wash != null, { chosen = it }, size) { p ->
                when (p) {
                    BATTERY -> BatteryPanel(bat)
                    1 -> SystemPanel(openMonitor)
                    MUSIC -> MusicPanel(media) { chosen = MUSIC }  // used: pausing it mustn't swap the card (and close the player)
                    3 -> ControlsPanel(st, !loud || short || wide, short)
                    else -> NotesPanel()
                }
            }
        }
        if (wide) Row(Modifier.fillMaxSize().padding(horizontal = 16.dp).padding(bottom = peek + 8.dp), horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(.42f)) { LaptopDrawing(st.optString("model"), st.optBoolean("screen"), openScreen) }
            Column(Modifier.weight(.58f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Dock(dock, panel) { chosen = it }
                panels(Modifier.weight(1f))
            }
        } else Column(Modifier.fillMaxSize().padding(horizontal = 16.dp).padding(bottom = PEEK + 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.fillMaxWidth(if (short) .45f else 1f)) { LaptopDrawing(st.optString("model"), st.optBoolean("screen"), openScreen) }
            Dock(dock, panel) { chosen = it }
            panels(Modifier.weight(1f))
            AnimatedVisibility(loud && !short, enter = expandVertically(spring(.85f, 300f)) + fadeIn(tween(260, 90)), exit = shrinkVertically(spring(1f, 300f)) + fadeOut(tween(140))) {
                VolumeBar(st, playing)
            }
        }
        Drawer(st, peek, openMonitor, openScreen)
    }
}

@Composable
private fun VolumeBar(st: JSONObject, alive: Boolean) {
    val vol = st.optJSONObject("volume") ?: return  // a computer that doesn't say (Windows, for now) has no bar
    if (vol.isNull("pct")) return
    val muted = vol.optBoolean("muted")
    WaveBar(if (muted) Icons.Rounded.VolumeOff else Icons.AutoMirrored.Rounded.VolumeUp, "Volume", vol.optInt("pct"), muted = muted, alive = alive && !muted,
        iconLabel = if (muted) "Unmute" else "Mute", onIcon = { toggleMute() }) { setVolume(it) }
}

internal fun setVolume(v: Int) {
    OrbitLink.send(JSONObject().put("t", "volume").put("v", v))
    assume { it.optJSONObject("volume")?.put("pct", v) }
}

internal fun setBrightness(v: Int) {
    OrbitLink.send(JSONObject().put("t", "brightness").put("v", v.coerceAtLeast(1)))
    assume { it.put("brightness", v.coerceAtLeast(1)) }
}

private fun toggleMute() {
    OrbitLink.act(JSONObject().put("t", "run").put("cmd", "mute"))
    assume { st -> st.optJSONObject("volume")?.let { it.put("muted", !it.optBoolean("muted")) } }
}

/** Icons in a row; the picked one opens to show its name, with a pill that slides over to it. */
@Composable
private fun Dock(items: List<Panel>, at: Int, pick: (Int) -> Unit) {
    val haptic = rememberHaptic()
    val spots = remember { mutableStateMapOf<Int, Pair<Float, Float>>() }
    val (x, w) = spots[at] ?: (0f to 0f)
    val px by animateFloatAsState(x, spring(.78f, 380f), label = "pill x")
    val pw by animateFloatAsState(w, spring(.78f, 380f), label = "pill width")
    val side = if (androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp < 390) 12.dp else 16.dp
    Box(Modifier.fillMaxWidth().height(46.dp)) {
        if (pw > 0f) Box(Modifier.fillMaxHeight().width(with(LocalDensity.current) { pw.toDp() }).graphicsLayer { translationX = px }
            .clip(RoundedCornerShape(16.dp)).background(Orbit.Text.copy(alpha = .12f)))
        Row(Modifier.fillMaxSize(), horizontalArrangement = Arrangement.SpaceBetween) {
            items.forEachIndexed { i, p ->
                val on = i == at
                Row(Modifier.fillMaxHeight().onGloballyPositioned { spots[i] = it.positionInParent().x to it.size.width.toFloat() }
                    .clip(RoundedCornerShape(16.dp)).clickable { if (!on) haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); pick(i) }
                    .semantics { contentDescription = p.label; selected = on }.padding(horizontal = side), verticalAlignment = Alignment.CenterVertically) {
                    val tint by animateColorAsState(if (on) Orbit.Violet else Orbit.Text.copy(alpha = .58f), label = "tint")
                    Icon(p.icon, null, tint = tint, modifier = Modifier.size(22.dp))
                    AnimatedVisibility(on, enter = expandHorizontally(spring(.8f, 380f)) + fadeIn(tween(200, 60)), exit = shrinkHorizontally(spring(1f, 420f)) + fadeOut(tween(90))) {
                        Text(p.label, Modifier.padding(start = 9.dp), style = MaterialTheme.typography.labelLarge, maxLines = 1, softWrap = false)
                    }
                }
            }
        }
    }
}

/** The big card under the dock. Swipe it to move along the dock. */
@Composable
private fun PanelHost(at: Int, n: Int, bare: Boolean, go: (Int) -> Unit, modifier: Modifier, content: @Composable (Int) -> Unit) {
    val haptic = rememberHaptic()
    val now by rememberUpdatedState(at)
    val shape = RoundedCornerShape(24.dp)
    val plain = Orbit.wash == "plain"
    val bg by animateColorAsState(if (bare) Orbit.Text.copy(alpha = 0f) else if (plain) Orbit.Surface else Orbit.Text.copy(alpha = .06f), tween(400), label = "card")
    val edge by animateColorAsState(if (bare) Orbit.Text.copy(alpha = 0f) else if (plain) Orbit.Line else Orbit.Text.copy(alpha = .09f), tween(400), label = "edge")
    Box(modifier.fillMaxWidth().clip(shape).background(bg).border(1.dp, edge, shape).pointerInput(Unit) {
        var moved = 0f
        detectHorizontalDragGestures(onDragStart = { moved = 0f }, onDragEnd = {
            val to = (now + if (moved < 0) 1 else -1).coerceIn(0, n - 1)
            if (abs(moved) > 48.dp.toPx() && to != now) { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); go(to) }
        }) { c, dx -> c.consume(); moved += dx }
    }) {
        AnimatedContent(at, transitionSpec = {
            val dir = if (targetState > initialState) 1 else -1
            (slideInHorizontally(spring(.9f, 380f)) { it / 6 * dir } + fadeIn(tween(240, 50)) + scaleIn(spring(.9f, 380f), .97f)) togetherWith
                (slideOutHorizontally(tween(200)) { -it / 8 * dir } + fadeOut(tween(160)) + scaleOut(tween(200), .96f))
        }, label = "panel") { p -> Box(Modifier.fillMaxSize().then(if (p == MUSIC && bare) Modifier.padding(start = 4.dp, end = 4.dp, bottom = 12.dp) else Modifier.padding(16.dp))) { content(p) } }
    }
}

// ---------------------------------------------------------------- the panels

internal fun hoursText(min: Int) = if (min >= 60) "${min / 60} h ${min % 60} min" else "$min min"

internal val POWER = mapOf("power-saver" to (Icons.Rounded.Eco to "Saver"), "balanced" to (Icons.Rounded.Balance to "Balanced"),
    "performance" to (Icons.Rounded.Bolt to "Performance"))

/** The laptop's power: what it last said, and switching its mode. */
internal class Power(val info: JSONObject?, val mode: String, val set: (String) -> Unit) {
    val modes = info?.optJSONArray("modes")?.let { a -> (0 until a.length()).map { a.optString(it) }.filter { it in POWER } }.orEmpty()

    /** "2 h 40 min left", "full in 35 min", "Plugged in"… */
    fun words(bat: JSONObject): String {
        val left = info?.optInt("left") ?: 0
        val status = bat.optString("status")
        return when {
            left > 0 && status == "Charging" -> "full in ${hoursText(left)}"
            left > 0 && status == "Discharging" -> "${hoursText(left)} left"
            status == "Discharging" -> "On battery"
            status == "Charging" -> "Charging"
            status == "Full" -> "Full"
            else -> "Plugged in"
        }
    }
}

/** The last answers, with whose they are: a card that comes (back) on screen shows them at once, and all agree. */
private var lastPower by mutableStateOf<Pair<String, JSONObject>?>(null)
private var lastTop by mutableStateOf<Pair<String, JSONObject>?>(null)

@Composable
internal fun rememberPower(): Power {
    val who by OrbitLink.laptopName.collectAsState()
    val link by OrbitLink.state.collectAsState()
    LaunchedEffect(who, link) {
        while (true) {  // only while something showing it is on screen
            OrbitLink.request(JSONObject().put("t", "power_info")) { r -> if (r.has("modes")) lastPower = who to r }
            delay(30_000)
        }
    }
    val info = lastPower?.takeIf { it.first == who }?.second
    fun show(m: String) { lastPower = lastPower?.let { (w, i) -> w to JSONObject(i.toString()).put("mode", m) } }
    return Power(info, info?.optString("mode").orEmpty()) { m ->
        val was = info?.optString("mode").orEmpty()
        show(m)
        OrbitLink.request(JSONObject().put("t", "power_mode").put("mode", m)) { r ->
            if (!r.optBoolean("ok")) { show(was); OrbitLink.toast.value = r.optString("msg").ifEmpty { "The computer couldn't change its power mode" } }
        }
    }
}

/** The battery over the last 24 hours, an hour a bar: green while charging, the last one now. */
@Composable
internal fun HourBars(hours: org.json.JSONArray, modifier: Modifier, says: String = "Battery over the last 24 hours", top: Int = 100) {
    // a computer is rarely busy for a whole hour: its bars are measured against its busiest one
    val full = if (top > 0) top else maxOf(35, (0 until hours.length()).maxOf { hours.optJSONArray(it)?.optInt(0) ?: 0 } * 11 / 10)
    var there by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { there = true }
    val up by animateFloatAsState(if (there) 1f else 0f, spring(.8f, 120f), label = "bars")
    val (ink, now, ok) = Triple(Orbit.Text.copy(alpha = .20f), Orbit.Indigo, Orbit.Ok.copy(alpha = .62f))
    Canvas(modifier.semantics { contentDescription = says }) {
        val n = hours.length(); val gap = minOf(4.dp.toPx(), size.width / n * .3f); val w = (size.width - gap * (n - 1)) / n
        for (i in 0 until n) {
            val h = hours.optJSONArray(i)
            val top = ((h?.optInt(0) ?: 3) / full.toFloat() * up).coerceAtLeast(.03f) * size.height
            drawRoundRect(if (i == n - 1) now else if (h?.optBoolean(1) == true) ok else ink, Offset(i * (w + gap), size.height - top),
                androidx.compose.ui.geometry.Size(w, top), androidx.compose.ui.geometry.CornerRadius(minOf(3.dp.toPx(), w / 2)))
        }
    }
}

@Composable
internal fun PowerSwitch(p: Power) {
    if (p.modes.size > 1) SlideSwitch(p.modes.map { POWER.getValue(it) }, p.modes.indexOf(p.mode)) { p.set(p.modes[it]) }
}

@Composable
private fun BatteryPanel(bat: JSONObject?) {
    val power = rememberPower()
    val info = power.info
    if (bat == null) return PcPanel(power)
    BoxWithConstraints(Modifier.fillMaxSize()) {
    val low = maxHeight < 190.dp  // sideways: the figures shrink, so the buttons keep their height
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(if (low) 6.dp else 10.dp)) {
        Row(verticalAlignment = Alignment.Bottom) {
            val big = if (low) 34.sp else 54.sp
            Text("${bat.optInt("pct")}", fontFamily = Orbit.Mono, fontSize = big, lineHeight = big, fontWeight = FontWeight.SemiBold, letterSpacing = (-3).sp)
            Text("%", Modifier.padding(start = 5.dp, bottom = 5.dp), color = soft, style = MaterialTheme.typography.titleMedium)
            Column(Modifier.weight(1f).padding(bottom = 4.dp), horizontalAlignment = Alignment.End) {
                val status = bat.optString("status")
                Text(power.words(bat), style = MaterialTheme.typography.titleSmall)
                info?.optDouble("watts")?.takeIf { it > 0 }?.let {
                    Text((if (status == "Charging") "charging at " else "using ") + "%.1f W".format(it), color = soft, style = MaterialTheme.typography.labelMedium)
                }
            }
        }
        val hours = info?.optJSONArray("hours")
        if (!low && hours != null && hours.length() > 0) Column(Modifier.weight(1f)) {
            HourBars(hours, Modifier.fillMaxWidth().weight(1f))
            HourAxis()
        } else Spacer(Modifier.weight(1f))
        PowerSwitch(power)
    }
    }
}

@Composable
private fun HourAxis() = Row(Modifier.fillMaxWidth().padding(top = 5.dp), horizontalArrangement = Arrangement.SpaceBetween) {
    val f = java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault())
    for (h in listOf(23, 17, 11, 5, 0)) Text(if (h == 0) "now" else f.format(java.util.Date(System.currentTimeMillis() - h * 3_600_000L)),
        color = soft, fontFamily = Orbit.Mono, fontSize = 10.sp)
}

/** How long it's been on: "42" "min", "5:12" "h", "3" "days". */
internal fun upFor(secs: Long): Pair<String, String> {
    val m = secs / 60
    return when { m < 60 -> "$m" to "min on"; m < 48 * 60 -> "%d:%02d".format(m / 60, m % 60) to "h on"; else -> "${m / 1440}" to "days on" }
}

/** A computer without a battery: how long it's been on, room on its drive, how busy it was today, a sleep timer, and its power modes. */
@Composable
private fun PcPanel(p: Power) = BoxWithConstraints(Modifier.fillMaxSize()) {
    val low = maxHeight < 290.dp  // the volume bar is up, or a small phone
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(if (low) 8.dp else 10.dp)) {
    val info = p.info ?: return@Column Text("Asking the computer…", color = soft)
    PcFacts(info, if (low) 44 else 54)
    val hours = info.optJSONArray("hours")
    if (hours != null && hours.length() > 0) Column(Modifier.weight(1f)) {
        if (!low) Text("How busy it was", Modifier.padding(bottom = 8.dp), color = soft, style = MaterialTheme.typography.labelMedium)
        HourBars(hours, Modifier.fillMaxWidth().weight(1f), "How busy the computer was, the last 24 hours", 0)
        HourAxis()
    } else Spacer(Modifier.weight(1f))
    SleepTimer(p)
    PowerSwitch(p)
    }
}

@Composable
internal fun PcFacts(info: JSONObject, size: Int) = Row(verticalAlignment = Alignment.Bottom) {
    val (n, unit) = upFor(info.optLong("uptime"))
    Text(n, fontFamily = Orbit.Mono, fontSize = size.sp, lineHeight = size.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-3).sp)
    Text(unit, Modifier.padding(start = 6.dp, bottom = 5.dp), color = soft, style = MaterialTheme.typography.titleMedium)
    info.optJSONObject("disk")?.takeIf { it.optLong("total") > 0 }?.let { d ->
        Column(Modifier.weight(1f).padding(bottom = 4.dp), horizontalAlignment = Alignment.End) {
            Text("${human(d.optLong("free"))} free", style = MaterialTheme.typography.titleSmall)
            Text("drive ${100 - d.optLong("free") * 100 / d.optLong("total")}% full", color = soft, style = MaterialTheme.typography.labelMedium)
        }
    }
}

/** "Sleep in": tap a time and the computer goes to sleep then, whatever happens to this phone; tap again to cancel. */
@Composable
internal fun SleepTimer(p: Power) {
    val haptic = rememberHaptic()
    var at by remember(p.info?.optLong("sleep_at")) { mutableStateOf(p.info?.optLong("sleep_at") ?: 0L) }
    var now by remember { mutableStateOf(System.currentTimeMillis() / 1000) }
    LaunchedEffect(at) { while (at > 0) { now = System.currentTimeMillis() / 1000; if (now >= at) at = 0; delay(1000) } }
    fun set(min: Int) {
        haptic.performHapticFeedback(if (min > 0) HapticFeedbackType.Confirm else HapticFeedbackType.Reject)
        OrbitLink.request(JSONObject().put("t", "sleep_in").put("min", min)) { r ->
            if (r.optBoolean("ok")) { at = r.optLong("sleep_at"); now = System.currentTimeMillis() / 1000 } else OrbitLink.toast.value = r.optString("msg").ifEmpty { "This computer needs the newest Orbit Link for that" }
        }
    }
    Row(Modifier.fillMaxWidth().height(46.dp).clip(RoundedCornerShape(14.dp)).background(if (at > 0) Orbit.Indigo.copy(alpha = .18f) else Orbit.Navy.copy(alpha = .45f)).padding(3.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Rounded.Bedtime, null, Modifier.padding(start = 12.dp).size(17.dp), tint = if (at > 0) Orbit.Violet else soft)
        AnimatedContent(at > 0, Modifier.weight(1f), transitionSpec = { fadeIn(tween(200)) togetherWith fadeOut(tween(120)) }, label = "sleep") { on ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                if (on) {
                    val left = (at - now).coerceAtLeast(0)
                    Text("Sleeps in ${if (left >= 3600) "%d:%02d:%02d".format(left / 3600, left / 60 % 60, left % 60) else "%d:%02d".format(left / 60, left % 60)}", Modifier.weight(1f).padding(start = 9.dp), style = MaterialTheme.typography.labelLarge)
                    Box(Modifier.height(40.dp).clip(RoundedCornerShape(11.dp)).clickable { set(0) }.padding(horizontal = 16.dp), contentAlignment = Alignment.Center) { Text("Cancel", color = Orbit.Violet, style = MaterialTheme.typography.labelLarge) }
                } else {
                    Text("Sleep in", Modifier.padding(start = 9.dp), color = soft, style = MaterialTheme.typography.labelMedium)
                    for ((m, name) in listOf(30 to "30 min", 60 to "1 hour", 120 to "2 hours")) Box(Modifier.weight(1f).height(40.dp).clip(RoundedCornerShape(11.dp)).clickable(onClickLabel = "Sleep in $name") { set(m) }, contentAlignment = Alignment.Center) {
                        Text(name, style = MaterialTheme.typography.labelLarge, maxLines = 1)
                    }
                }
            }
        }
    }
}

/** What the laptop is doing now ("top"), asked every `every` ms while something shows it. */
@Composable
internal fun rememberTop(every: Long = 2000): JSONObject? {
    val who by OrbitLink.laptopName.collectAsState()
    LaunchedEffect(who) {
        while (true) {
            OrbitLink.request(JSONObject().put("t", "top")) { r -> if (r.has("cores")) lastTop = who to r }
            delay(every)
        }
    }
    return lastTop?.takeIf { it.first == who }?.second
}

/** The last minute of the processor (filled) and the memory (a line); it glides, it doesn't jump. */
@Composable
internal fun LoadChart(modifier: Modifier) {
    val cpu = load.map { it.first }
    val ram = load.map { it.second }
    val slide = remember { Animatable(1f) }
    LaunchedEffect(load.lastOrNull(), load.size) { if (load.isNotEmpty()) { slide.snapTo(0f); slide.animateTo(1f, tween(1900, easing = LinearEasing)) } }
    val (acc, ink) = Orbit.Indigo to Orbit.Text
    Canvas(modifier.semantics { contentDescription = "Processor and memory over the last minute" }) {
        fun line(v: List<Float>): Path {
            val dx = size.width / 29
            val p = Path()
            v.forEachIndexed { i, y ->
                val at = Offset(size.width - (v.size - 1 - i - 1 + slide.value) * dx, size.height - 3 - (size.height - 6) * (y / 100f).coerceIn(0f, 1f))
                if (i == 0) p.moveTo(at.x, at.y) else {
                    val before = Offset(at.x - dx, size.height - 3 - (size.height - 6) * (v[i - 1] / 100f).coerceIn(0f, 1f))
                    p.cubicTo(before.x + dx / 2, before.y, at.x - dx / 2, at.y, at.x, at.y)
                }
            }
            return p
        }
        if (cpu.size > 1) clipRect {
            val c = line(cpu)
            val dx = size.width / 29
            drawPath(Path().apply {
                addPath(c); lineTo(size.width + dx * (1 - slide.value), size.height); lineTo(size.width - (cpu.size - 2 + slide.value) * dx, size.height); close()
            }, Brush.verticalGradient(listOf(acc.copy(alpha = .35f), acc.copy(alpha = 0f))))
            drawPath(line(ram), ink, style = Stroke(1.6.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawPath(c, acc, style = Stroke(2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    }
}

@Composable
private fun SystemPanel(openMonitor: () -> Unit) {
    val t = rememberTop()
    if (t == null) { Text("Asking the computer…", color = soft); return }
    Column(Modifier.fillMaxSize().clickable(remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, null,
        onClickLabel = "Open the full monitor", onClick = openMonitor), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(Modifier.fillMaxWidth()) {
            val mem = t.optJSONObject("mem")
            val deg = t.optJSONObject("temp")?.optInt("cpu")?.takeIf { it > 0 }?.let { " · $it °C" }.orEmpty()
            BigNumber(load.lastOrNull()?.first?.roundToInt() ?: 0, "CPU$deg", Orbit.Indigo, Modifier.weight(1f))
            BigNumber(load.lastOrNull()?.second?.roundToInt() ?: 0, "RAM · ${human(mem?.optLong("used") ?: 0)}", Orbit.Text, Modifier.weight(1f))
            Icon(Icons.Rounded.ChevronRight, null, tint = soft, modifier = Modifier.size(20.dp))
        }
        LoadChart(Modifier.fillMaxWidth().weight(1f))
        val cores = t.optJSONArray("cores")
        if (cores != null) Row(Modifier.fillMaxWidth().height(38.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            for (i in 0 until minOf(cores.length(), 16)) {
                val f by animateFloatAsState(cores.optInt(i) / 100f, spring(1f, 60f), label = "core")
                Box(Modifier.weight(1f).fillMaxHeight().clip(RoundedCornerShape(6.dp)).background(Orbit.Navy.copy(alpha = .4f)), contentAlignment = Alignment.BottomCenter) {
                    Box(Modifier.fillMaxWidth().fillMaxHeight(f.coerceIn(.04f, 1f)).clip(RoundedCornerShape(6.dp)).background(Orbit.Text.copy(alpha = .45f)))
                }
            }
        }
    }
}

@Composable
internal fun BigNumber(v: Int, label: String, dot: Color, modifier: Modifier = Modifier) = Column(modifier) {
    Row(verticalAlignment = Alignment.Bottom) {
        AnimatedContent(v, transitionSpec = {
            val d = if (targetState > initialState) 1 else -1
            (androidx.compose.animation.slideInVertically(spring(.9f, 400f)) { it / 2 * d } + fadeIn(tween(180))) togetherWith
                (androidx.compose.animation.slideOutVertically(tween(180)) { -it / 2 * d } + fadeOut(tween(120)))
        }, label = "number") { Text("$it", fontFamily = Orbit.Mono, fontSize = 38.sp, lineHeight = 40.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-2).sp) }
        Text("%", Modifier.padding(start = 3.dp, bottom = 5.dp), color = soft, style = MaterialTheme.typography.labelLarge)
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp, 3.dp).clip(CircleShape).background(dot))
        Text(label, Modifier.padding(start = 6.dp), color = soft, style = MaterialTheme.typography.labelMedium, maxLines = 1)
    }
}

@Composable
internal fun MusicPanel(m: JSONObject?, used: () -> Unit = {}) {
    val song = rememberSong(m)
    val art = rememberArt(m)
    val haptic = rememberHaptic()
    val player = m?.optString("player").orEmpty()
    fun act(a: String, ms: Long = 0) {
        if (a != "seek") haptic.performHapticFeedback(HapticFeedbackType.VirtualKey)  // the seek bar and lyrics tick themselves
        used()
        mediaDo(player, a, ms)
    }
    var full by remember { mutableStateOf(false) }
    var at by remember { mutableStateOf(Rect.Zero) }
    if (full) LaptopPlayer(m, art, at, ::act) { full = false }
    val f = song.found
    Column(Modifier.fillMaxSize().onGloballyPositioned { at = Rect(it.positionOnScreen(), it.size.toSize()) }, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Box(Modifier.fillMaxWidth().weight(1f).clickable(remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, null,
            enabled = song.has, onClickLabel = "Open the player") { haptic.performHapticFeedback(HapticFeedbackType.ContextClick); used(); full = true }, contentAlignment = Alignment.CenterStart) {
            when {
                !song.has -> Text("Nothing playing. Start something on the computer and it shows here.", color = soft)
                f != null && f.synced.isNotEmpty() -> key(f) { LyricStage(f.synced, song.now, Modifier.fillMaxSize()) }
                !song.allowed -> Column {
                    Text("See the words as the song plays?", style = MaterialTheme.typography.titleMedium)
                    Text("Orbit asks lrclib.net, sending only the song's name, artist and album.", color = soft, style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(top = 4.dp))
                    TextButton(onClick = { haptic.performHapticFeedback(HapticFeedbackType.ToggleOn); song.allow(true) }, contentPadding = androidx.compose.foundation.layout.PaddingValues(0.dp)) { Text("Show the words") }
                }
                else -> Text(when {
                    song.looking -> "Looking for the words…"
                    f?.instrumental == true -> "No words: it's instrumental"
                    f != null && f.plain.isNotBlank() -> "Tap to read the words"
                    else -> "No words found for this song"
                }, color = soft, style = MaterialTheme.typography.titleMedium)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(44.dp).clip(RoundedCornerShape(11.dp)).background(Orbit.Text.copy(alpha = .10f)), contentAlignment = Alignment.Center) {
                if (art != null) Image(art.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                else Icon(Icons.Rounded.MusicNote, null, tint = soft)
            }
            Column(Modifier.weight(1f).padding(start = 11.dp)) {
                Text(if (song.has) m!!.optString("title") else "Nothing playing", style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(if (song.has) m!!.optString("artist").ifEmpty { player.removePrefix("org.mpris.MediaPlayer2.").substringBefore('.') } else "on the computer",
                    color = Orbit.Text.copy(alpha = .65f), style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            IconButton(onClick = { act("Previous") }, enabled = song.has, modifier = Modifier.size(42.dp)) { Icon(Icons.Rounded.SkipPrevious, "Previous") }
            Box(Modifier.size(44.dp).clip(CircleShape).background(if (song.has) Orbit.Text else Orbit.Text.copy(alpha = .12f))
                .clickable(enabled = song.has, onClickLabel = "Play or pause") { act("PlayPause") }, contentAlignment = Alignment.Center) {
                Icon(if (song.playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play or pause", tint = if (song.has) Orbit.Navy else soft)
            }
            IconButton(onClick = { act("Next") }, enabled = song.has, modifier = Modifier.size(42.dp)) { Icon(Icons.Rounded.SkipNext, "Next") }
        }
        if (song.has && song.len > 0) {
            val (ink, track) = Orbit.Text to Orbit.Text.copy(alpha = .18f)
            Canvas(Modifier.fillMaxWidth().height(4.dp)) {
                val r = androidx.compose.ui.geometry.CornerRadius(size.height / 2)
                drawRoundRect(track, cornerRadius = r)
                drawRoundRect(ink, size = size.copy(width = size.width * (song.now.longValue.toFloat() / song.len).coerceIn(0f, 1f)), cornerRadius = r)
            }
        }
    }
}

@Composable
private fun ControlsPanel(st: JSONObject, volumeHere: Boolean, short: Boolean) {
    var sound by remember { mutableStateOf<JSONObject?>(null) }
    var micMuted by remember { mutableStateOf(false) }
    fun change(edit: (JSONObject) -> Unit) { sound = sound?.let { JSONObject(it.toString()).also(edit) } }  // shown before the next poll
    fun load() = OrbitLink.request(JSONObject().put("t", "sound")) { r -> if (r.has("outputs")) { sound = r; micMuted = r.optJSONObject("mic")?.optBoolean("muted") == true } }
    LaunchedEffect(Unit) { while (true) { load(); delay(5000) } }
    val haptic = rememberHaptic()
    val volume: @Composable (Modifier) -> Unit = { m ->  // hidden, it takes no room at all
        androidx.compose.animation.AnimatedVisibility(volumeHere, m, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) { VolumeBar(st, false) }
    }
    val bright: @Composable (Modifier) -> Unit = { m ->
        if (!st.isNull("brightness")) WaveBar(Icons.Rounded.BrightnessMedium, "Brightness", st.optInt("brightness"), m, onChange = ::setBrightness)
    }
    val micBar: @Composable (Modifier) -> Unit = { m ->
        sound?.optJSONObject("mic")?.let { mic ->
            WaveBar(if (micMuted) Icons.Rounded.MicOff else Icons.Rounded.Mic, "Microphone", mic.optInt("pct"), m, muted = micMuted,
                iconLabel = if (micMuted) "Turn the microphone on" else "Mute the microphone",
                onIcon = { micMuted = !micMuted; OrbitLink.send(JSONObject().put("t", "mic").put("mute", micMuted)) }) {
                OrbitLink.send(JSONObject().put("t", "mic").put("v", it))
                change { s -> s.optJSONObject("mic")?.put("pct", it) }
            }
        }
    }
    val outputs: @Composable (Modifier, androidx.compose.ui.unit.Dp) -> Unit = { m, chip ->
        val outs = sound?.optJSONArray("outputs").objects().sortedByDescending { it.optBoolean("on") }
        if (outs.size > 1) Row(m.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for (o in outs) key(o.optInt("id")) {
                val on = o.optBoolean("on")
                val name = o.optString("name")
                Row(Modifier.height(chip).clip(RoundedCornerShape(13.dp)).background(Orbit.Text.copy(alpha = if (on) .17f else .06f))
                    .clickable(onClickLabel = "Play sound here") {
                        haptic.performHapticFeedback(HapticFeedbackType.SegmentTick)
                        change { s -> s.optJSONArray("outputs").objects().forEach { it.put("on", it.optInt("id") == o.optInt("id")) } }
                        OrbitLink.request(JSONObject().put("t", "output").put("sink", o.optInt("id"))) { r ->
                            if (!r.optBoolean("ok")) OrbitLink.toast.value = r.optString("msg").ifEmpty { "The computer couldn't switch" }
                            load()
                        }
                    }.semantics { selected = on }.padding(horizontal = 13.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(when { "HDMI" in name || "Display" in name -> Icons.Rounded.Monitor; "ead" in name -> Icons.Rounded.Headphones; else -> Icons.Rounded.Speaker },
                        null, tint = if (on) Orbit.Violet else soft, modifier = Modifier.size(17.dp))
                    Text(name.removeSuffix(" Output"), Modifier.padding(start = 8.dp), style = MaterialTheme.typography.labelMedium, maxLines = 1)
                }
            }
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val low = maxHeight < 190.dp && maxWidth > 360.dp  // sideways: two by two
        Column(if (short || low) Modifier.fillMaxSize().verticalScroll(rememberScrollState()) else Modifier.fillMaxSize(),
            verticalArrangement = if (short || low) Arrangement.spacedBy(if (low) 0.dp else 12.dp) else Arrangement.SpaceEvenly) {
            if (low) {
                Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    if (volumeHere) volume(Modifier.weight(1f))
                    bright(Modifier.weight(1f))
                }
                // no height for a second pair of sliders: the microphone is a mute button before the outputs
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (sound?.optJSONObject("mic") != null) Row(Modifier.height(36.dp).clip(RoundedCornerShape(13.dp)).background(Orbit.Text.copy(alpha = if (micMuted) .06f else .17f))
                        .clickable(onClickLabel = if (micMuted) "Turn the microphone on" else "Mute the microphone") {
                            haptic.performHapticFeedback(HapticFeedbackType.SegmentTick)
                            micMuted = !micMuted
                            OrbitLink.send(JSONObject().put("t", "mic").put("mute", micMuted))
                        }.padding(horizontal = 13.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(if (micMuted) Icons.Rounded.MicOff else Icons.Rounded.Mic, null, tint = if (micMuted) soft else Orbit.Violet, modifier = Modifier.size(17.dp))
                        Text(if (micMuted) "Mic off" else "Mic on", Modifier.padding(start = 8.dp), style = MaterialTheme.typography.labelMedium, maxLines = 1)
                    }
                    outputs(Modifier.weight(1f), 36.dp)
                }
            } else {
                volume(Modifier.fillMaxWidth())
                bright(Modifier.fillMaxWidth())
                micBar(Modifier.fillMaxWidth())
                outputs(Modifier.fillMaxWidth(), 40.dp)
            }
    if (st.isNull("brightness") && sound == null && st.isNull("volume")) Text("This computer doesn't offer sound or brightness controls yet.", color = soft)
        }
    }
}

/** The newest notes, pinned first. A tap opens it, plus starts a new one. */
@Composable
private fun ColumnScope.NoteLines(notes: List<JSONObject>, open: (String) -> Unit) {
    notes.forEach { n ->
        val done = n.optBoolean("done")
        val items = n.optJSONArray("items").objects()
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp)).background(Orbit.Text.copy(alpha = .06f))
            .clickable(onClickLabel = "Open note") { open(n.optString("id")) }.padding(horizontal = 13.dp, vertical = 11.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(noteTitle(n).ifBlank { "Untitled" }, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium,
                color = Orbit.Text.copy(alpha = if (done) .5f else 1f), textDecoration = if (done) androidx.compose.ui.text.style.TextDecoration.LineThrough else null)
            val end = if (items.isNotEmpty()) "${items.count { it.optBoolean("done") }}/${items.size}"
                else n.optLong("remind").takeIf { it > 0 && !n.optBoolean("reminded") }?.let { whenText(it * 1000) }.orEmpty()
            if (end.isNotEmpty()) Text(end, Modifier.padding(start = 10.dp), color = soft, fontFamily = Orbit.Mono, style = MaterialTheme.typography.labelMedium)
        }
    }
}

@Composable
private fun NotesPanel() {
    val notes by OrbitLink.notes.collectAsState()
    val state by OrbitLink.state.collectAsState()
    var sheet by remember { mutableStateOf<String?>(null) }  // "" for the whole list
    val sorted = notes.sortedWith(compareBy<JSONObject> { it.optBoolean("done") }.thenByDescending { it.optBoolean("pinned") }.thenByDescending { it.optLong("time") })
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val room = ((maxHeight - 52.dp) / 52.dp).toInt().coerceAtLeast(1)
        Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (sorted.isEmpty()) Text("No notes yet. What you write here also shows on your computer.", color = soft)
            NoteLines(sorted.take(room)) { sheet = it }
            Spacer(Modifier.weight(1f))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (sorted.size > room) Pill(Modifier.weight(1f), Icons.AutoMirrored.Rounded.StickyNote2, "All ${sorted.size}") { sheet = "" }
                if (state == LinkState.Online) Pill(Modifier.weight(1f), Icons.Rounded.Add, "New note", primary = true) {
                    sheet = java.util.UUID.randomUUID().toString().replace("-", "").take(12)
                }
            }
        }
    }
    sheet?.let { NotesSheet(it.ifEmpty { null }) { sheet = null } }
}

// ---------------------------------------------------------------- the drawer of shortcuts

private val PEEK = 113.dp
private val DEFAULTS = listOf("lock", "sleep", "view", "screenshot", "caffeine", "mic", "mute", "pen", "board", "send", "hotspot", "desk")

/** One thing the drawer can do. `more`: what holding it offers. */
internal class Shortcut(val id: String, val name: String, val icon: ImageVector, val on: Boolean = false, val more: List<Pair<String, () -> Unit>> = emptyList(),
                       val act: () -> Unit)

/** The shortcuts shown, in the user's order, and the ones left over. Unknown ones (a deleted command) drop out. */
internal fun shortcutOrder(saved: String?, known: List<String>, max: Int = 16): Pair<List<String>, List<String>> {
    val shown = (saved?.split(",") ?: DEFAULTS).filter { it in known }.distinct().take(max)
    return shown to known.filter { it !in shown }
}

/** Which place in the grid a dragged button is over. */
internal fun cellAt(x: Float, y: Float, w: Float, h: Float, cols: Int, n: Int): Int =
    ((y / h).toInt().coerceAtLeast(0) * cols + (x / w).toInt().coerceIn(0, cols - 1)).coerceIn(0, n - 1)

@Composable
internal fun shortcuts(st: JSONObject, openMonitor: () -> Unit, openScreen: () -> Unit, confirm: (String, String, () -> Unit) -> Unit): List<Shortcut> {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val prefs = remember { ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE) }
    val cmds by OrbitLink.commands.collectAsState()
    val link by OrbitLink.state.collectAsState()
    val slept by OrbitLink.sleeping.collectAsState()
    var awake by remember(st.optBoolean("insomnia")) { mutableStateOf(st.optBoolean("insomnia")) }
    var hotspot by remember { mutableStateOf(prefs.getBoolean("hotspot_on", false)) }
    var micOff by remember { mutableStateOf(false) }
    LaunchedEffect(link) { OrbitLink.request(JSONObject().put("t", "sound")) { r -> r.optJSONObject("mic")?.let { micOff = it.optBoolean("muted") } } }
    val files = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) { Transfers.send(uris, ""); OrbitLink.toast.value = "Sending ${uris.size} to the computer" }
    }
    fun run(id: String, done: String? = null) = OrbitLink.act(JSONObject().put("t", "run").put("cmd", id), done)
    fun caffeine(want: Boolean) {
        awake = want
        assume { it.put("insomnia", want) }
        OrbitLink.act(JSONObject().put("t", "insomnia").put("on", want), if (want) "Caffeine Mode on: the computer stays awake with the lid closed" else "Caffeine Mode off")
    }
    fun hotspot(want: Boolean) {
        hotspot = want
        prefs.edit { putBoolean("hotspot_on", want) }
        if (want) PhoneControls.hotspotPrompt()
        OrbitLink.request(JSONObject().put("t", "hotspot").put("on", want)) { r ->
            if (want && !r.optBoolean("ok")) { hotspot = false; prefs.edit { putBoolean("hotspot_on", false) } }
            r.optString("msg").takeIf { it.isNotEmpty() }?.let { OrbitLink.toast.value = it }
        }
    }
    fun pen(mode: String) = ctx.startActivity(Intent(ctx, PenActivity::class.java).putExtra("mode", mode))
    fun view() = ctx.startActivity(Intent(ctx, ScreenActivity::class.java).putExtra("view", true))
    fun shot() = run("screenshot", "Screenshot taken")
    val muted = st.optJSONObject("volume")?.optBoolean("muted") == true
    val built = listOf(
        Shortcut("lock", if (st.optBoolean("locked")) "Locked" else "Lock", Icons.Rounded.Lock, st.optBoolean("locked")) { run("lock", "Computer locked"); assume { it.put("locked", true) } },
        Shortcut("sleep", if (slept && link != LinkState.Online) "Asleep" else "Sleep", Icons.Rounded.Bedtime, slept && link != LinkState.Online) {
            confirm("Put the computer to sleep?", "Sleep") { OrbitLink.sleeping.value = true; run("sleep", "The computer is going to sleep") }
        },
        Shortcut("view", "Screen", Icons.Rounded.ScreenShare, more = listOf("See the computer's screen" to ::view, "Use as a second screen" to openScreen)) { view() },
        Shortcut("screenshot", "Screenshot", Icons.Rounded.Screenshot, more = listOf("Now" to ::shot, "In 3 seconds" to { scope.launch { delay(3000); shot() } })) { shot() },
        Shortcut("caffeine", "Caffeine", Icons.Rounded.Coffee, awake, listOf("Just stay awake" to { caffeine(true) }, "Stay awake on this phone's hotspot" to { caffeine(true); hotspot(true) })) {
            if (awake) { caffeine(false); if (hotspot) hotspot(false) } else caffeine(true)
        },
        Shortcut("mic", if (micOff) "Mic off" else "Mic", if (micOff) Icons.Rounded.MicOff else Icons.Rounded.Mic, micOff) { micOff = !micOff; OrbitLink.act(JSONObject().put("t", "mic").put("mute", micOff)) },
        Shortcut("mute", if (muted) "Muted" else "Mute", Icons.Rounded.VolumeOff, muted) { toggleMute() },
        Shortcut("pen", "Pen", Icons.Rounded.Draw) { pen("Pen") },
        Shortcut("board", "Board", Icons.Rounded.Gesture) { pen("Board") },
        Shortcut("send", "Send files", Icons.Rounded.UploadFile) { files.launch(arrayOf("*/*")) },
        Shortcut("hotspot", "Hotspot", Icons.Rounded.WifiTethering, hotspot) { hotspot(!hotspot) },
        Shortcut("desk", "Desk mode", Icons.Rounded.Dock) { ctx.startActivity(Intent(ctx, DeskActivity::class.java)) },
        Shortcut("monitor", "Monitor", Icons.Rounded.Speed, act = openMonitor),
    )
    val ids = built.map { it.id }.toSet()
    return built + cmds.filter { it.optString("id") !in ids }.map { c ->
        val name = c.optString("name")
        Shortcut(c.optString("id"), name, commandIcon(c.optString("icon"))) {
            if (c.optBoolean("confirm")) confirm("$name?", name) { run(c.optString("id"), "$name: done") } else run(c.optString("id"), "$name: done")
        }
    }
}

private fun shadeAlpha() = if (Orbit.dark) .72f else .4f

@Composable
private fun Drawer(st: JSONObject, peek: androidx.compose.ui.unit.Dp, openMonitor: () -> Unit, openScreen: () -> Unit) {
    var ask by remember { mutableStateOf<Triple<String, String, () -> Unit>?>(null) }
    val all = shortcuts(st, openMonitor, openScreen) { q, yes, act -> ask = Triple(q, yes, act) }
    ask?.let { (q, yes, act) ->
        AlertDialog({ ask = null }, { TextButton({ ask = null; act() }) { Text(yes) } }, dismissButton = { TextButton({ ask = null }) { Text("Cancel") } },
            title = { Text(q) }, text = if (yes == "Sleep") ({ Text("Orbit Link disconnects until the computer wakes up.") }) else null, containerColor = Orbit.Surface)
    }
    val ctx = LocalContext.current
    val prefs = remember { ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE) }
    var saved by remember { mutableStateOf(prefs.getString("shortcuts", null)) }
    fun save(l: List<String>) { saved = l.joinToString(","); prefs.edit { putString("shortcuts", saved) } }
    val by = all.associateBy { it.id }
    val (shown, spare) = shortcutOrder(saved, all.map { it.id })
    var edit by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val haptic = rememberHaptic()
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val rows = (shown.size + 3) / 4
        val cellH = 84.dp
        val tall = minOf(maxHeight - 40.dp, 30.dp + cellH * maxOf(rows, 1) + 60.dp + if (edit && spare.isNotEmpty()) 86.dp else 0.dp)
        val travel = with(LocalDensity.current) { (tall - peek).toPx() }
        val up = remember { Animatable(0f) }  // 0: only the first row peeks out, 1: open
        fun go(open: Boolean, v: Float = 0f) {
            if (!open) edit = false
            haptic.performHapticFeedback(if (open) HapticFeedbackType.GestureThresholdActivate else HapticFeedbackType.GestureEnd)
            scope.launch { up.animateTo(if (open) 1f else 0f, spring(.78f, 260f), v) }
        }
        BackHandler(up.targetValue > .5f) { go(false) }
        LaunchedEffect(Unit) { snapshotFlow { up.value }.collect { drawerUp.floatValue = it } }
        DisposableEffect(Unit) { onDispose { drawerUp.floatValue = 0f } }
        if (up.value > .01f) Box(Modifier.fillMaxSize().graphicsLayer { alpha = up.value.coerceIn(0f, 1f) }.background(Color.Black.copy(alpha = shadeAlpha()))
            .pointerInput(Unit) { detectTapGestures { go(false) } })
        val shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(tall + 40.dp).offset { IntOffset(0, (40.dp.toPx() + (1 - up.value) * travel).roundToInt()) }  // 40: under the edge, for the overshoot
            .clip(shape).background(Orbit.Surface).border(1.dp, Orbit.Line, shape)
            .draggable(rememberDraggableState { d ->
                val next = up.value - d / travel
                scope.launch { up.snapTo(if (next > 1f) 1f + (next - 1f) * .25f else next.coerceAtLeast(-.04f)) }
            }, Orientation.Vertical, onDragStopped = { v -> go(if (abs(v) > 700) v < 0 else up.value > .5f, -v / travel) })) {
            Box(Modifier.fillMaxWidth().height(30.dp).clickable(remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, null,
                onClickLabel = if (up.targetValue > .5f) "Close the shortcuts" else "All shortcuts") { go(up.targetValue < .5f) }, contentAlignment = Alignment.Center) {
                Box(Modifier.size(42.dp, 5.dp).clip(CircleShape).background(Orbit.Text.copy(alpha = .3f)).semantics { contentDescription = "Shortcuts drawer" })
            }
            ShortcutGrid(shown.mapNotNull { by[it] }, edit, cellH, up.value, { save(it) }) { save(shown - it) }
            AnimatedVisibility(edit && spare.isNotEmpty(), Modifier.fillMaxWidth()) {
                Row(Modifier.fillMaxWidth().height(86.dp).horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
                    for (id in spare) by[id]?.let { sc ->
                        ShortcutButton(sc, Modifier.width(78.dp), badge = Icons.Rounded.Add) {
                            if (shown.size < 16) { haptic.performHapticFeedback(HapticFeedbackType.Confirm); save(shown + id) } else OrbitLink.toast.value = "Take one out first: the drawer holds 16"
                        }
                    }
                }
            }
            Row(Modifier.padding(horizontal = 16.dp, vertical = 6.dp).fillMaxWidth().height(44.dp).graphicsLayer { alpha = ((up.value - .5f) * 2).coerceIn(0f, 1f) }.clip(RoundedCornerShape(14.dp))
                .background(if (edit) Orbit.Indigo else Orbit.SurfaceHigh).clickable { edit = !edit; haptic.performHapticFeedback(HapticFeedbackType.Confirm) },
                horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
                val c = if (edit) Orbit.OnAccent else Orbit.Text
                Icon(if (edit) Icons.Rounded.Check else Icons.Rounded.Edit, null, tint = c, modifier = Modifier.size(18.dp))
                Text(if (edit) "Done" else "Edit shortcuts", Modifier.padding(start = 9.dp), color = c, style = MaterialTheme.typography.labelLarge)
            }
        }
    }
}

/** Four across. While editing, drag one and the others make room; tap one to take it out. */
@Composable
private fun ShortcutGrid(items: List<Shortcut>, edit: Boolean, cellH: androidx.compose.ui.unit.Dp, up: Float, save: (List<String>) -> Unit, remove: (String) -> Unit) {
    val haptic = rememberHaptic()
    BoxWithConstraints(Modifier.fillMaxWidth().padding(horizontal = 12.dp).height(cellH * maxOf(1, (items.size + 3) / 4))) {
        val (w, h) = with(LocalDensity.current) { (maxWidth / 4).toPx() to cellH.toPx() }
        var order by remember(items.map { it.id }) { mutableStateOf(items.map { it.id }) }
        var held by remember { mutableStateOf<String?>(null) }
        var finger by remember { mutableStateOf(Offset.Zero) }  // the held button's middle
        val latest by rememberUpdatedState(order)
        items.forEach { sc ->
            key(sc.id) {
                val i = order.indexOf(sc.id).coerceAtLeast(0)
                val mine = held == sc.id
                val home = IntOffset((i % 4 * w).roundToInt(), (i / 4 * h).roundToInt())
                val spot by animateIntOffsetAsState(home, spring(.75f, 420f, IntOffset.VisibilityThreshold), label = "spot")
                val lift by animateFloatAsState(if (mine) 1.14f else 1f, spring(.55f, 500f), label = "lift")
                val row = i / 4
                ShortcutButton(sc, Modifier.zIndex(if (mine) 1f else 0f).width(maxWidth / 4).height(cellH)
                    .offset { if (mine) IntOffset((finger.x - w / 2).roundToInt(), (finger.y - h / 2).roundToInt()) else spot }
                    .graphicsLayer {
                        scaleX = lift; scaleY = lift
                        if (row > 0) { val p = ((up - .08f - row * .10f) * 2.4f).coerceIn(0f, 1f); alpha = p; translationY = (1 - p) * 22.dp.toPx() }  // rows arrive one after another
                    }
                    .then(if (!edit) Modifier else Modifier.pointerInput(sc.id) {
                        detectDragGestures(onDragStart = { at ->
                            val k = latest.indexOf(sc.id)
                            finger = Offset(k % 4 * w + at.x, k / 4 * h + at.y); held = sc.id
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                        }, onDragEnd = { held = null; haptic.performHapticFeedback(HapticFeedbackType.GestureEnd); save(latest) }, onDragCancel = { held = null }) { c, d ->
                            c.consume()
                            finger += d
                            val to = cellAt(finger.x, finger.y, w, h, 4, latest.size)
                            if (to != latest.indexOf(sc.id)) { order = (latest - sc.id).toMutableList().apply { add(to, sc.id) }; haptic.performHapticFeedback(HapticFeedbackType.SegmentTick) }
                        }
                    }), badge = if (edit && !mine) Icons.Rounded.Close else null, edit = edit) { if (edit) remove(sc.id) else sc.act() }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ShortcutButton(sc: Shortcut, modifier: Modifier, badge: ImageVector? = null, edit: Boolean = false, tap: () -> Unit) {
    val haptic = rememberHaptic()
    var menu by remember { mutableStateOf(false) }
    val touch = remember { androidx.compose.foundation.interaction.MutableInteractionSource() }
    var down by remember { mutableStateOf(false) }
    LaunchedEffect(touch) { touch.interactions.collect { down = it is androidx.compose.foundation.interaction.PressInteraction.Press } }
    val push by animateFloatAsState(if (down) .88f else 1f, spring(.45f, 700f), label = "push")
    val round by animateFloatAsState(if (sc.on) 19f else 28f, spring(.55f, 380f), label = "corner")
    val bg by animateColorAsState(if (sc.on) Orbit.Indigo else Orbit.SurfaceHigh, label = "fill")
    val moreAct = sc.more.takeIf { it.isNotEmpty() && !edit && badge == null }
    Column(modifier.combinedClickable(touch, null, onClickLabel = sc.name, onLongClickLabel = moreAct?.let { "More choices" },
        onLongClick = moreAct?.let { { haptic.performHapticFeedback(HapticFeedbackType.LongPress); menu = true } }) {
        haptic.performHapticFeedback(if (sc.on) HapticFeedbackType.ToggleOff else HapticFeedbackType.VirtualKey); tap()
    }, horizontalAlignment = Alignment.CenterHorizontally) {
        Box {
            Box(Modifier.size(56.dp).graphicsLayer { scaleX = push; scaleY = push }.clip(RoundedCornerShape(round.dp)).background(bg), contentAlignment = Alignment.Center) {
                Icon(sc.icon, null, tint = if (sc.on) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(23.dp))
            }
            if (moreAct != null) Box(Modifier.align(Alignment.TopEnd).size(5.dp).clip(CircleShape).background(soft))
            if (badge != null) Box(Modifier.align(Alignment.TopEnd).size(20.dp).clip(CircleShape).background(Orbit.Text), contentAlignment = Alignment.Center) {
                Icon(badge, null, tint = Orbit.Navy, modifier = Modifier.size(13.dp))
            }
            DropdownMenu(menu, { menu = false }, containerColor = Orbit.SurfaceHigh, shape = RoundedCornerShape(18.dp)) {
                sc.more.forEach { (label, act) ->
                    DropdownMenuItem({ Text(label) }, { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); menu = false; act() })
                }
            }
        }
        Text(sc.name, Modifier.padding(top = 6.dp), color = Orbit.Text.copy(alpha = .75f), style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

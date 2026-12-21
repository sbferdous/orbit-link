package local.orbit

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.BatteryChargingFull
import androidx.compose.material.icons.rounded.BatteryStd
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.BrightnessMedium
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.Coffee
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.automirrored.rounded.StickyNote2
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.ScreenShare
import androidx.compose.material.icons.rounded.Screenshot
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.VolumeOff
import androidx.compose.material.icons.rounded.WifiTethering
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.boundsInRoot
import org.json.JSONObject

/** Home: the laptop drawn with its live wallpaper, then cards that each do something on it. */
@Composable
fun DashboardScreen(openMonitor: () -> Unit, openScreen: () -> Unit) {
    val s by OrbitLink.stats.collectAsState()
    val st = s
    if (st == null) {
        Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center) {
            CircularProgressIndicator(color = Orbit.Violet)
            Spacer(Modifier.height(12.dp))
            Text("Waiting for the laptop…", color = Orbit.Dim)
        }
        return
    }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        LaptopDrawing(st.optString("model"), st.optBoolean("screen"), openScreen)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val bat = st.optJSONObject("battery")
            val pct = bat?.optInt("pct") ?: 100
            val charging = bat?.optString("status") in listOf("Charging", "Full")
            Stat(Modifier.weight(1f), if (charging) Icons.Rounded.BatteryChargingFull else Icons.Rounded.BatteryStd,
                "Battery", bat?.let { "$pct" } ?: "AC", if (bat != null) "%" else "", pct / 100f, pct < 20, openMonitor)
            Stat(Modifier.weight(1f), Icons.Rounded.Memory, "CPU", "${st.optInt("cpu")}",
                "% · ${st.optJSONObject("mem")?.optInt("pct") ?: 0}% RAM", st.optInt("cpu") / 100f, false, openMonitor)
        }
        Caffeine(st.optBoolean("insomnia"))
        OtherPhones()
        Media(st.optJSONObject("media"))
        Controls(st)
        QuickActions(st)
        Spacer(Modifier.height(8.dp))
    }
}

private val LID = RoundedCornerShape(topStart = 10.dp, topEnd = 10.dp, bottomStart = 2.dp, bottomEnd = 2.dp)

/**
 * The laptop itself, showing the wallpaper that's on its screen right now. When the laptop turns the
 * second screen on, a phone swoops in on the side it's arranged on; tap it to use this phone as that screen.
 */
@Composable
private fun LaptopDrawing(model: String, screenOn: Boolean, openScreen: () -> Unit) {
    val wall by OrbitLink.lapWall.collectAsState()
    var layout by remember { mutableStateOf(JSONObject()) }
    LaunchedEffect(screenOn) {
        if (screenOn) OrbitLink.request(JSONObject().put("t", "screen").put("do", "status")) { r ->
            r.optJSONObject("layout")?.let { layout = it }
        }
    }
    val haptic = LocalHapticFeedback.current
    var was by remember { mutableStateOf(screenOn) } // buzz when the phone arrives, not every time Home opens
    LaunchedEffect(screenOn) { if (screenOn && !was) haptic.performHapticFeedback(HapticFeedbackType.ToggleOn); was = screenOn }
    val p by animateFloatAsState(if (screenOn) 1f else 0f, spring(dampingRatio = .62f, stiffness = Spring.StiffnessLow), label = "phone")
    val side = layout.optString("side", "right")
    val portrait = layout.optBoolean("portrait")
    val across = side == "left" || side == "right"
    BoxWithConstraints(Modifier.fillMaxWidth().padding(top = 6.dp)) {
        val q = p.coerceIn(0f, 1f)
        val lapW = maxWidth * (.72f - (if (across) .16f else .1f) * q)
        val lidH = lapW * 10f / 16f
        val (phW, phH) = when {
            across && portrait -> lidH * .9f * 9f / 20f to lidH * .9f
            across -> lapW * .42f to lapW * .42f * 9f / 20f
            portrait -> lidH * .55f * 9f / 20f to lidH * .55f
            else -> lapW * .4f to lapW * .4f * 9f / 20f
        }
        val gap = 10.dp
        val phone = @Composable {
            // the slot grows with p so the laptop glides aside; the phone itself flies in from outside
            val slot = if (across) Modifier.width((phW + gap) * q).height(lidH) else Modifier.height((phH + gap) * q).fillMaxWidth()
            val dir = if (side == "left" || side == "top") -1f else 1f
            Box(slot, contentAlignment = Alignment.Center) {
                Box(
                    Modifier.requiredSize(phW, phH)
                        .graphicsLayer {
                            alpha = q
                            val d = (1f - p) * 90.dp.toPx() * dir
                            if (across) translationX = d else translationY = d
                        }
                        .clip(RoundedCornerShape(7.dp)).background(Color(0xFF0B0C0D))
                        .border(1.5.dp, Orbit.Indigo, RoundedCornerShape(7.dp))
                        .clickable(enabled = screenOn, onClickLabel = "Use this phone as the second screen") {
                            haptic.performHapticFeedback(HapticFeedbackType.Confirm); openScreen()
                        },
                    contentAlignment = if (portrait) Alignment.TopCenter else Alignment.CenterStart,
                ) { Box(Modifier.padding(5.dp).size(4.dp).clip(CircleShape).background(Color(0xFF2A2C30))) }
            }
        }
        val laptop = @Composable { OrbitLaptop(lapW, wall) }
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            when (side) {
                "left" -> Row(verticalAlignment = Alignment.Top) { phone(); laptop() }
                "right" -> Row(verticalAlignment = Alignment.Top) { laptop(); phone() }
                "top" -> { phone(); laptop() }
                else -> { laptop(); phone() }
            }
            if (model.isNotEmpty()) Text(model, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium,
                modifier = Modifier.padding(top = 8.dp))
            if (q > .5f) Text("Tap the phone to use it as the second screen", color = Orbit.Dim,
                style = MaterialTheme.typography.labelSmall, modifier = Modifier.graphicsLayer { alpha = q })
        }
    }
}

/**
 * The laptop on Home; tap it and it flies out into the orbit menu, round this phone (the sun: the
 * device in your hand), with the other devices on their own orbits.
 */
@Composable
private fun OrbitLaptop(width: androidx.compose.ui.unit.Dp, wall: android.graphics.Bitmap?) {
    var bounds by remember { mutableStateOf(androidx.compose.ui.geometry.Rect.Zero) }
    val own by OrbitLink.ownWall.collectAsState()
    val state by OrbitLink.state.collectAsState()
    val name by OrbitLink.laptopName.collectAsState()
    val stats by OrbitLink.stats.collectAsState()
    val peers by OrbitLink.peers.collectAsState()
    val others by OrbitLink.computers.collectAsState()
    val haptic = LocalHapticFeedback.current
    LaunchedEffect(Unit) { if (OrbitLink.ownWall.value == null) OrbitLink.loadOwnWall() }
    Laptop(width, wall, Modifier
        .onGloballyPositioned { bounds = it.boundsInRoot() }
        .graphicsLayer { alpha = if (OrbitMenu.visible) 0f else 1f }  // the menu draws it while open
        .clickable(onClickLabel = "Show your devices") {
            haptic.performHapticFeedback(HapticFeedbackType.ContextClick)
            val online = state == LinkState.Online
            val cpu = stats?.optInt("cpu") ?: 0
            // shortcut: no battery means a desktop; a chassis field from the laptop would be exact
            val kind = if (stats?.optJSONObject("battery") == null) "desktop" else "laptop"
            val me = "${android.os.Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} ${android.os.Build.MODEL}"
            OrbitMenu.show(
                OrbitDevice(me, "phone", true, "this phone", own?.asImageBitmap()),
                listOf(OrbitDevice(name.ifEmpty { "Laptop" }, kind, online,
                    if (online) "online · CPU $cpu%" else "away", wall?.asImageBitmap())) +
                    others.map { c -> OrbitDevice(c.optString("name").ifEmpty { "Computer" }, "laptop", false, "tap to switch", null) } +
                    peers.map { p -> OrbitDevice(p.name, "phone", true,
                        if (p.battery >= 0) "${p.battery}%${if (p.charging) " · charging" else ""} · via ${name.ifEmpty { "the laptop" }}"
                        else "via ${name.ifEmpty { "the laptop" }}", null) },
                bounds,
            ) { d ->
                // shortcut: one computer connected at a time; the others are a tap away (switchTo)
                val other = others.firstOrNull { (it.optString("name").ifEmpty { "Computer" }) == d.name && d.kind != "phone" && !d.online }
                if (other != null) { OrbitLink.switchTo(other.optString("fp")); OrbitLink.toast.value = "Switching to ${d.name}"; return@show }
                OrbitLink.toast.value = when {
                    d.kind == "phone" -> "${d.name}: ring it, send it files or links below, under Your other phones"
                    d.online -> "${d.name} is the computer shown here"
                    else -> "${d.name} isn't connected. Open Orbit Link on it to connect"
                }
            }
        })
}

@Composable
private fun Laptop(width: androidx.compose.ui.unit.Dp, wall: android.graphics.Bitmap?, modifier: Modifier = Modifier) {
    Column(modifier.width(width / .86f), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.width(width).aspectRatio(16f / 10f).clip(LID).background(Color(0xFF0B0C0D))
                .border(1.dp, Color(0xFF3A3D42), LID).padding(6.dp),
        ) {
            val shape = RoundedCornerShape(4.dp)
            if (wall != null) Image(wall.asImageBitmap(), "The laptop's wallpaper", Modifier.fillMaxSize().clip(shape),
                contentScale = ContentScale.Crop)
            else Box(Modifier.fillMaxSize().clip(shape).background(Orbit.SurfaceHigh))
        }
        Box(
            Modifier.fillMaxWidth().height(9.dp)
                .clip(RoundedCornerShape(topStart = 2.dp, topEnd = 2.dp, bottomStart = 9.dp, bottomEnd = 9.dp))
                .background(Brush.verticalGradient(listOf(Color(0xFFC9CCD1), Color(0xFF9A9EA5)))),
            contentAlignment = Alignment.TopCenter,
        ) {
            Box(Modifier.width(44.dp).height(4.dp).clip(RoundedCornerShape(bottomStart = 5.dp, bottomEnd = 5.dp))
                .background(Color(0xFF7E828A)))
        }
    }
}

@Composable
private fun Stat(modifier: Modifier, icon: ImageVector, label: String, value: String, unit: String, frac: Float,
                 low: Boolean, onClick: () -> Unit) {
    Card(modifier.clip(RoundedCornerShape(Orbit.Radius)).clickable(onClickLabel = "Open Monitor", onClick = onClick)) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(icon, null, tint = Orbit.Dim, modifier = Modifier.size(15.dp))
                Spacer(Modifier.width(5.dp))
                Text(label, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                Icon(Icons.Rounded.ChevronRight, null, tint = Orbit.Dim, modifier = Modifier.size(16.dp))
            }
            Row(verticalAlignment = Alignment.Bottom) {
                Text(value, fontFamily = Orbit.Mono, fontSize = 24.sp, fontWeight = FontWeight.W500, letterSpacing = (-0.8).sp)
                Text(unit, color = Orbit.Dim, style = MaterialTheme.typography.labelSmall, maxLines = 1,
                    modifier = Modifier.padding(start = 4.dp, bottom = 4.dp))
            }
            Spacer(Modifier.height(6.dp))
            Bar(frac, if (low) Orbit.Bad else Orbit.Indigo)
        }
    }
}

@Composable
fun Bar(frac: Float, color: Color) = Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(Orbit.Line)) {
    Box(Modifier.fillMaxWidth(frac.coerceIn(0f, 1f)).height(4.dp).clip(CircleShape).background(color))
}

@Composable
private fun Toggle(on: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    val haptic = LocalHapticFeedback.current
    Switch(checked = on, enabled = enabled, onCheckedChange = {
        haptic.performHapticFeedback(if (it) HapticFeedbackType.ToggleOn else HapticFeedbackType.ToggleOff); onChange(it)
    },
    colors = SwitchDefaults.colors(checkedTrackColor = Orbit.Indigo, checkedThumbColor = Orbit.OnAccent))
}

@Composable
private fun TitleRow(icon: ImageVector, title: String, sub: String?, tint: Color = Orbit.Text, end: @Composable () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall)
            if (sub != null) Text(sub, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
        }
        end()
    }
}

/**
 * Caffeine Mode: the laptop stays awake with the lid shut. Turning it on asks once whether you're heading out,
 * and if so brings up the phone's hotspot (Android only lets you flip that yourself: one tap) for the laptop to join.
 */
@Composable
private fun Caffeine(on: Boolean) {
    val ctx = LocalContext.current
    val prefs = ctx.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE)
    var local by remember(on) { mutableStateOf(on) }
    var hotspot by remember { mutableStateOf(prefs.getBoolean("hotspot_on", false)) }
    var ask by remember { mutableStateOf(false) }
    fun setHotspot(want: Boolean) {
        hotspot = want
        prefs.edit().putBoolean("hotspot_on", want).apply()
        if (want) PhoneControls.hotspotPrompt()
        OrbitLink.request(JSONObject().put("t", "hotspot").put("on", want)) { r ->
            if (want && !r.optBoolean("ok")) { hotspot = false; prefs.edit().putBoolean("hotspot_on", false).apply() }
            r.optString("msg").takeIf { it.isNotEmpty() }?.let { OrbitLink.toast.value = it }
        }
    }
    fun setCaffeine(want: Boolean) {
        local = want
        OrbitLink.act(JSONObject().put("t", "insomnia").put("on", want), if (want) "Caffeine Mode on" else "Caffeine Mode off")
    }
    Card(Modifier.fillMaxWidth()) {
        TitleRow(Icons.Rounded.Coffee, "Caffeine Mode",
            "Stays awake with the lid closed" + if (local && hotspot) " · on your hotspot" else "", Orbit.Violet) {
            Toggle(local) { want ->
                if (want) ask = true
                else { setCaffeine(false); if (hotspot) setHotspot(false) }
            }
        }
    }
    if (ask) androidx.compose.material3.AlertDialog(
        onDismissRequest = { ask = false },
        icon = { Icon(Icons.Rounded.WifiTethering, null, tint = Orbit.Violet) },
        title = { Text("Taking the laptop out?") },
        text = { Text("Turn on this phone's hotspot and the laptop switches to it by itself.") },
        confirmButton = {
            androidx.compose.material3.TextButton(onClick = { ask = false; setCaffeine(true); setHotspot(true) }) { Text("Use hotspot") }
        },
        dismissButton = {
            androidx.compose.material3.TextButton(onClick = { ask = false; setCaffeine(true) }) { Text("Just Caffeine") }
        },
        containerColor = Orbit.Surface,
    )
}

@Composable
fun Pill(modifier: Modifier, icon: ImageVector, label: String, primary: Boolean = false, onClick: () -> Unit) {
    val haptic = LocalHapticFeedback.current
    Row(
        modifier.height(38.dp).clip(RoundedCornerShape(11.dp)).background(if (primary) Orbit.Indigo else Orbit.SurfaceHigh)
            .clickable { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); onClick() }.padding(horizontal = 10.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center,
    ) {
        Icon(icon, null, tint = if (primary) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(17.dp))
        Spacer(Modifier.width(6.dp))
        Text(label, color = if (primary) Orbit.OnAccent else Orbit.Text, style = MaterialTheme.typography.labelLarge, maxLines = 1)
    }
}

/** Each lights up only while the laptop is actually in that state. */
@Composable
private fun QuickActions(st: JSONObject) {
    var sleep by remember { mutableStateOf(false) }
    val link by OrbitLink.state.collectAsState()
    val slept by OrbitLink.sleeping.collectAsState()
    val haptic = LocalHapticFeedback.current
    fun run(id: String, done: String) = OrbitLink.act(JSONObject().put("t", "run").put("cmd", id), done)
    val ctx = androidx.compose.ui.platform.LocalContext.current
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf(
            Triple(Icons.Rounded.Lock, (if (st.optBoolean("locked")) "Locked" else "Lock") to st.optBoolean("locked")) { run("lock", "Laptop locked") },
            Triple(Icons.Rounded.Bedtime, (if (slept && link != LinkState.Online) "Asleep" else "Sleep") to (slept && link != LinkState.Online)) { sleep = true },
            Triple(Icons.Rounded.ScreenShare, "Screen" to false) {  // the laptop's own screen, lid open or closed
                ctx.startActivity(android.content.Intent(ctx, ScreenActivity::class.java).putExtra("view", true))
            },
            Triple(Icons.Rounded.Screenshot, "Screenshot" to false) { run("screenshot", "Screenshot taken") },
            Triple(Icons.Rounded.VolumeOff, (if (st.optJSONObject("volume")?.optBoolean("muted") == true) "Muted" else "Mute") to
                (st.optJSONObject("volume")?.optBoolean("muted") == true)) { run("mute", "Sound toggled") },
        ).forEach { (icon, lab, act) ->
            val (label, on) = lab
            Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                Box(
                    Modifier.fillMaxWidth().height(50.dp).clip(RoundedCornerShape(Orbit.Radius))
                        .background(if (on) Orbit.Indigo else Orbit.Surface)
                        .border(if (on) 0.dp else 1.dp, Orbit.Line, RoundedCornerShape(Orbit.Radius))
                        .clickable(onClickLabel = label) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); act() },
                    contentAlignment = Alignment.Center,
                ) { Icon(icon, label, tint = if (on) Orbit.OnAccent else Orbit.Text) }
                Text(label, color = if (on) Orbit.Text else Orbit.Dim, style = MaterialTheme.typography.labelSmall,
                    modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
    if (sleep) androidx.compose.material3.AlertDialog(
        onDismissRequest = { sleep = false },
        title = { Text("Put the laptop to sleep?") },
        text = { Text("Orbit Link disconnects until the laptop wakes up.") },
        confirmButton = { androidx.compose.material3.TextButton(onClick = {
            sleep = false; OrbitLink.sleeping.value = true; run("sleep", "Laptop is going to sleep")
        }) { Text("Sleep") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { sleep = false }) { Text("Cancel") } },
        containerColor = Orbit.Surface,
    )
}

@Composable
private fun Controls(st: JSONObject) {
    val vol = st.optJSONObject("volume")
    Card(Modifier.fillMaxWidth()) {
        Column {
            LiveSlider(Icons.AutoMirrored.Rounded.VolumeUp, "Volume", vol?.optInt("pct", 0) ?: 0, 100) {
                OrbitLink.send(JSONObject().put("t", "volume").put("v", it))
            }
            if (!st.isNull("brightness")) {
                LiveSlider(Icons.Rounded.BrightnessMedium, "Brightness", st.optInt("brightness"), 100) {
                    OrbitLink.send(JSONObject().put("t", "brightness").put("v", it.coerceAtLeast(1)))
                }
            }
        }
    }
}

/** Slider that ignores the laptop's 2-second stats while the finger is on it. */
@Composable
private fun LiveSlider(icon: ImageVector, label: String, value: Int, max: Int, onChange: (Int) -> Unit) {
    var dragging by remember { mutableStateOf(false) }
    var local by remember { mutableStateOf(value.toFloat()) }
    if (!dragging) local = value.toFloat()
    var lastSent by remember { mutableStateOf(-1) }
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, tint = Orbit.Text, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(12.dp))
            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
            Text("${local.toInt()}%", fontFamily = Orbit.Mono, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
        }
        Slider(
            value = local, valueRange = 0f..max.toFloat(), modifier = Modifier.height(30.dp),
            onValueChange = {
                dragging = true; local = it
                val v = it.toInt()
                if (kotlin.math.abs(v - lastSent) >= 2) { lastSent = v; onChange(v) }
            },
            onValueChangeFinished = { dragging = false; onChange(local.toInt()) },
            colors = SliderDefaults.colors(thumbColor = Orbit.Text, activeTrackColor = Orbit.Text,
                inactiveTrackColor = Orbit.Line),
        )
    }
}

/** The laptop's player (Spotify, a browser tab, mpv…): always here, so the controls are where you expect them. */
@Composable
private fun Media(m: JSONObject?) {
    val has = m != null && m.optString("title").isNotEmpty()
    val playing = m?.optString("status") == "Playing"
    val player = m?.optString("player").orEmpty()
    val haptic = LocalHapticFeedback.current
    fun act(a: String) {
        haptic.performHapticFeedback(HapticFeedbackType.VirtualKey)
        OrbitLink.send(JSONObject().put("t", "media").put("player", player).put("a", a))
    }
    val artId = m?.optString("art").orEmpty()
    var art by remember { mutableStateOf<android.graphics.Bitmap?>(null) }
    LaunchedEffect(artId) {
        art = null
        if (artId.isNotEmpty()) OrbitLink.request(JSONObject().put("t", "lapart").put("id", artId)) { r ->
            val d = r.optString("data")
            if (d.isNotEmpty()) art = android.util.Base64.decode(d, android.util.Base64.NO_WRAP)
                .let { android.graphics.BitmapFactory.decodeByteArray(it, 0, it.size) }
        }
    }
    Card(Modifier.fillMaxWidth()) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(52.dp).clip(RoundedCornerShape(10.dp)).background(Orbit.SurfaceHigh), contentAlignment = Alignment.Center) {
                    val a = art
                    if (a != null) Image(a.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                    else Icon(Icons.Rounded.MusicNote, null, tint = Orbit.Dim)
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("On the laptop", color = Orbit.Dim, style = MaterialTheme.typography.labelSmall)
                    Text(if (has) m!!.optString("title") else "Nothing playing", style = MaterialTheme.typography.titleSmall,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(if (has) m!!.optString("artist").ifEmpty { player.removePrefix("org.mpris.MediaPlayer2.").substringBefore('.') }
                        else "Play something on the laptop to control it here",
                        color = Orbit.Dim, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelMedium)
                }
            }
            val len = m?.optLong("len") ?: 0L
            if (has && len > 0) {
                var drag by remember { mutableStateOf<Float?>(null) }
                val pos = drag ?: (m!!.optLong("pos").toFloat() / len).coerceIn(0f, 1f)
                Slider(pos, { drag = it }, enabled = m!!.optBoolean("seek"), modifier = Modifier.height(30.dp).padding(top = 6.dp),
                    onValueChangeFinished = {
                        drag?.let { OrbitLink.send(JSONObject().put("t", "media").put("player", player).put("a", "seek").put("ms", (it * len).toLong())) }
                        drag = null
                    },
                    colors = SliderDefaults.colors(thumbColor = Orbit.Text, activeTrackColor = Orbit.Text, inactiveTrackColor = Orbit.Line))
                Row {
                    Text(clock(pos * len), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim, modifier = Modifier.weight(1f))
                    Text(clock(len.toFloat()), fontFamily = Orbit.Mono, fontSize = 11.sp, color = Orbit.Dim)
                }
            }
            Row(Modifier.fillMaxWidth().padding(top = 4.dp), horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { act("Previous") }, enabled = has) { Icon(Icons.Rounded.SkipPrevious, "Previous") }
                Spacer(Modifier.width(14.dp))
                Box(Modifier.size(48.dp).clip(CircleShape).background(if (has) Orbit.Text else Orbit.SurfaceHigh)
                    .clickable(enabled = has, onClickLabel = "Play or pause") { act("PlayPause") },
                    contentAlignment = Alignment.Center) {
                    Icon(if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play or pause",
                        tint = if (has) Orbit.Navy else Orbit.Dim)
                }
                Spacer(Modifier.width(14.dp))
                IconButton(onClick = { act("Next") }, enabled = has) { Icon(Icons.Rounded.SkipNext, "Next") }
            }
        }
    }
}

private fun clock(ms: Float): String { val s = (ms / 1000).toInt(); return "%d:%02d".format(s / 60, s % 60) }

/** Notes shared with the laptop, opened from the note icon in the top bar. */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun NotesSheet(close: () -> Unit) = androidx.compose.material3.ModalBottomSheet(onDismissRequest = close,
    containerColor = Orbit.Surface) {
    Box(Modifier.padding(horizontal = 12.dp).padding(bottom = 24.dp)) { Notes() }
}

@Composable
private fun Notes() {
    val notes by OrbitLink.notes.collectAsState()
    var text by remember { mutableStateOf("") }
    val haptic = LocalHapticFeedback.current
    fun save(n: JSONObject) = OrbitLink.send(JSONObject().put("t", "note_save").put("note", n))
    Box(Modifier.fillMaxWidth()) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.AutoMirrored.Rounded.StickyNote2, null, tint = Orbit.Violet, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(12.dp))
                Text("Notes", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                Text("shared with the laptop", color = Orbit.Dim, style = MaterialTheme.typography.labelSmall)
            }
            notes.take(40).forEach { n ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    androidx.compose.material3.Checkbox(n.optBoolean("done"), {
                        haptic.performHapticFeedback(if (it) HapticFeedbackType.ToggleOn else HapticFeedbackType.ToggleOff)
                        save(JSONObject(n.toString()).put("done", it))
                    }, colors = androidx.compose.material3.CheckboxDefaults.colors(checkedColor = Orbit.Indigo, checkmarkColor = Orbit.OnAccent))
                    Text(n.optString("text"), modifier = Modifier.weight(1f), maxLines = 3, overflow = TextOverflow.Ellipsis,
                        color = if (n.optBoolean("done")) Orbit.Dim else Orbit.Text,
                        textDecoration = if (n.optBoolean("done")) androidx.compose.ui.text.style.TextDecoration.LineThrough else null)
                    IconButton(onClick = { OrbitLink.send(JSONObject().put("t", "note_delete").put("id", n.optString("id"))) }) {
                        Icon(Icons.Rounded.Close, "Delete note", tint = Orbit.Dim, modifier = Modifier.size(18.dp))
                    }
                }
            }
            androidx.compose.material3.OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().padding(top = 6.dp),
                placeholder = { Text("Add a note…") }, singleLine = true, shape = RoundedCornerShape(12.dp),
                keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(imeAction = androidx.compose.ui.text.input.ImeAction.Done),
                keyboardActions = androidx.compose.foundation.text.KeyboardActions(onDone = {
                    if (text.isNotBlank()) { save(JSONObject().put("text", text.trim())); text = "" }
                }))
        }
    }
}

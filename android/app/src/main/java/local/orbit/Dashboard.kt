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
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.BatteryChargingFull
import androidx.compose.material.icons.rounded.BatteryStd
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.BrightnessMedium
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.Coffee
import androidx.compose.material.icons.rounded.Dock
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
import androidx.compose.ui.layout.positionOnScreen
import androidx.compose.ui.unit.toSize
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.MutableTransitionState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.window.PopupProperties
import org.json.JSONObject

/**
 * Home on one screen, like the laptop's window: the laptop and its numbers, what's playing, the sliders and actions,
 * the other phones. Weights share out the height, so a small phone gets smaller cards instead of a scroll.
 */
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
        Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 6.dp),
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
        Media(st.optJSONObject("media"))
        Controls(st)
        QuickActions(Modifier.fillMaxWidth().weight(1f), st)
        OtherPhones(compact = true)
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
                OrbitDevice(me, "phone", true, "this phone", own?.asImageBitmap(),
                    PhoneDesign.of(android.os.Build.MANUFACTURER, android.os.Build.MODEL)),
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
private fun Tile(modifier: Modifier, label: String, onClick: () -> Unit, content: @Composable BoxScope.() -> Unit) {
    val shape = RoundedCornerShape(Orbit.Radius)
    Box(modifier.clip(shape).background(Orbit.Surface).border(1.dp, Orbit.Line, shape)
        .clickable(onClickLabel = label, onClick = onClick).padding(12.dp), content = content)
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

/**
 * Caffeine Mode, from the cup in the top bar: the laptop stays awake with the lid shut. The cup steams while it's on;
 * tapped, a panel grows out of it with the switch. Turning it on asks there whether you're heading out, and if so
 * brings up the phone's hotspot (Android only lets you flip that yourself: one tap) for the laptop to join.
 */
@Composable
fun CaffeineCup(on: Boolean) {
    val ctx = LocalContext.current
    val prefs = ctx.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE)
    var local by remember(on) { mutableStateOf(on) }
    var hotspot by remember { mutableStateOf(prefs.getBoolean("hotspot_on", false)) }
    var ask by remember { mutableStateOf(false) }
    var open by remember { mutableStateOf(false) }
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
    val haptic = LocalHapticFeedback.current
    val shown = remember { MutableTransitionState(false) }
    shown.targetState = open
    val density = androidx.compose.ui.platform.LocalDensity.current
    val screenW = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp
    val width = minOf(340, screenW - 40).dp  // + 8 dp each side for its shadow
    var cupX by remember { mutableStateOf(0f) }
    // under the cup and kept on screen; the same sum gives the point it grows from
    val place = { cup: Int, window: Int, w: Int ->
        val margin = with(density) { 12.dp.roundToPx() }
        (cup - w / 2).coerceIn(margin, (window - w - margin).coerceAtLeast(margin))
    }
    val origin = with(density) {
        val w = (width + 16.dp).roundToPx()
        TransformOrigin((cupX - place(cupX.toInt(), screenW.dp.roundToPx(), w)) / w, 0f)
    }
    Box(Modifier.onGloballyPositioned { cupX = it.boundsInWindow().center.x }) {
        IconButton(onClick = { haptic.performHapticFeedback(HapticFeedbackType.ContextClick); open = true }) {
            Box(Modifier.size(28.dp)) {
                if (local) Steam(Modifier.matchParentSize())
                Icon(Icons.Rounded.Coffee, if (local) "Caffeine Mode is on" else "Caffeine Mode",
                    tint = if (local) Orbit.Indigo else Orbit.Dim, modifier = Modifier.size(22.dp).align(Alignment.BottomCenter))
            }
        }
        // grows out of the cup, like the laptop's hover cards. A tap outside (the cup too) closes it.
        if (shown.currentState || shown.targetState) Popup(
            popupPositionProvider = remember(density) {
                object : PopupPositionProvider {
                    override fun calculatePosition(anchorBounds: IntRect, windowSize: IntSize, layoutDirection: LayoutDirection,
                                                   popupContentSize: IntSize) =
                        IntOffset(place(anchorBounds.center.x, windowSize.width, popupContentSize.width), anchorBounds.bottom)
                }
            },
            onDismissRequest = { open = false; ask = false },
            properties = PopupProperties(focusable = true),
        ) {
            AnimatedVisibility(shown,
                enter = scaleIn(spring(dampingRatio = .72f, stiffness = Spring.StiffnessMediumLow), .2f, origin) + fadeIn(),
                exit = scaleOut(spring(stiffness = Spring.StiffnessMedium), .2f, origin) + fadeOut()) {
                val shape = RoundedCornerShape(Orbit.Radius)
                Column(Modifier.padding(8.dp).width(width).shadow(10.dp, shape).clip(shape).background(Orbit.Surface)
                    .border(1.dp, Orbit.Line, shape).animateContentSize().padding(16.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.Coffee, null, tint = Orbit.Violet, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text("Caffeine Mode", style = MaterialTheme.typography.titleSmall)
                            Text("The laptop stays awake with the lid closed" + if (local && hotspot) " · on your hotspot" else "",
                                color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                        }
                        Spacer(Modifier.width(8.dp))
                        Toggle(local || ask) { want ->
                            when {
                                want -> ask = true
                                ask -> ask = false  // changed their mind before answering
                                else -> { setCaffeine(false); if (hotspot) setHotspot(false) }
                            }
                        }
                    }
                    if (ask) {
                        androidx.compose.material3.HorizontalDivider(Modifier.padding(vertical = 12.dp), color = Orbit.Line)
                        Row(verticalAlignment = Alignment.Top) {
                            Icon(Icons.Rounded.WifiTethering, null, tint = Orbit.Violet, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(12.dp))
                            Column {
                                Text("Taking the laptop out?", style = MaterialTheme.typography.titleSmall)
                                Text("Turn on this phone's hotspot and the laptop switches to it by itself.",
                                    color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                            }
                        }
                        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                            androidx.compose.material3.TextButton(onClick = { ask = false; setCaffeine(true) }) { Text("Just Caffeine") }
                            androidx.compose.material3.TextButton(onClick = {  // the phone's hotspot screen opens next: out of the way
                                ask = false; open = false; setCaffeine(true); setHotspot(true)
                            }) { Text("Use hotspot") }
                        }
                    }
                    androidx.compose.material3.HorizontalDivider(Modifier.padding(vertical = 12.dp), color = Orbit.Line)
                    val ctx = LocalContext.current
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                        .clickable(onClickLabel = "Open Desk mode") { open = false; ctx.startActivity(android.content.Intent(ctx, DeskActivity::class.java)) },
                        verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.Dock, null, tint = Orbit.Violet, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text("Desk mode", style = MaterialTheme.typography.titleSmall)
                            Text("A clock and big laptop buttons on the phone's stand · also opens when you turn a charging phone sideways",
                                color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                        }
                        Icon(Icons.Rounded.ChevronRight, null, tint = Orbit.Dim)
                    }
                }
            }
        }
    }
}

/** Two wisps rising off the cup while Caffeine Mode is on. Only composed then, so nothing runs while it's off. */
@Composable
private fun Steam(modifier: Modifier) {
    val t by rememberInfiniteTransition(label = "steam").animateFloat(0f, 1f,
        infiniteRepeatable(tween(1800, easing = LinearEasing)), label = "rise")
    val color = Orbit.Indigo
    Canvas(modifier) {
        val u = size.width / 28f  // the box is 28 dp; the cup's rim sits 8 dp down
        for (i in 0..1) {
            val f = (t + i * .5f) % 1f
            val x = (10.5f + i * 4.5f) * u
            val y = (8f - f * 3f) * u
            val wisp = Path().apply { moveTo(x, y); cubicTo(x + 1.6f * u, y - 1.6f * u, x - 1.6f * u, y - 3.2f * u, x, y - 5f * u) }
            drawPath(wisp, color.copy(alpha = (1f - f) * .9f), style = Stroke(1.5f * u, cap = StrokeCap.Round))
        }
    }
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

/** In one row; each lights up only while the laptop is actually in that state. */
@Composable
private fun QuickActions(modifier: Modifier, st: JSONObject) {
    var sleep by remember { mutableStateOf(false) }
    val link by OrbitLink.state.collectAsState()
    val slept by OrbitLink.sleeping.collectAsState()
    val haptic = LocalHapticFeedback.current
    fun run(id: String, done: String) = OrbitLink.act(JSONObject().put("t", "run").put("cmd", id), done)
    val ctx = LocalContext.current
    val asleep = slept && link != LinkState.Online
    val actions = listOf(
        Triple(Icons.Rounded.Lock, (if (st.optBoolean("locked")) "Locked" else "Lock") to st.optBoolean("locked")) { run("lock", "Laptop locked") },
        Triple(Icons.Rounded.Bedtime, (if (asleep) "Asleep" else "Sleep") to asleep) { sleep = true },
        Triple(Icons.Rounded.ScreenShare, "Screen" to false) {  // the laptop's own screen, lid open or closed
            ctx.startActivity(android.content.Intent(ctx, ScreenActivity::class.java).putExtra("view", true))
        },
        Triple(Icons.Rounded.Screenshot, "Screenshot" to false) { run("screenshot", "Screenshot taken") },
    )
    val shape = RoundedCornerShape(Orbit.Radius)
    Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        for (pair in actions.chunked(4)) Row(Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for ((icon, lab, act) in pair) {
                val (label, on) = lab
                Column(
                    Modifier.weight(1f).fillMaxHeight().clip(shape).background(if (on) Orbit.Indigo else Orbit.Surface)
                        .border(if (on) 0.dp else 1.dp, Orbit.Line, shape)
                        .clickable(onClickLabel = label) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); act() }
                        .padding(6.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
                ) {
                    Icon(icon, null, tint = if (on) Orbit.OnAccent else Orbit.Text)
                    Text(label, color = if (on) Orbit.OnAccent else Orbit.Dim, style = MaterialTheme.typography.labelMedium,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
                }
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

/** Volume, and brightness when the laptop has a screen it can dim: wide bars, as in the phone's quick settings. */
@Composable
private fun Controls(st: JSONObject) {
    val vol = st.optJSONObject("volume")
    val muted = vol?.optBoolean("muted") == true
    Level(if (muted) Icons.Rounded.VolumeOff else Icons.AutoMirrored.Rounded.VolumeUp, "Volume", vol?.optInt("pct", 0) ?: 0, muted,
        if (muted) "Unmute" else "Mute", { OrbitLink.act(JSONObject().put("t", "run").put("cmd", "mute"), "Sound toggled") }) {
        OrbitLink.send(JSONObject().put("t", "volume").put("v", it))
    }
    if (!st.isNull("brightness")) Level(Icons.Rounded.BrightnessMedium, "Brightness", st.optInt("brightness")) {
        OrbitLink.send(JSONObject().put("t", "brightness").put("v", it.coerceAtLeast(1)))
    }
}

/**
 * A level you slide sideways: the light fill is the level. Like a slider, it ignores the laptop's 2-second stats while
 * the finger is on it. Tapping the icon does `onIcon` (mute); tapping elsewhere sets the level where it lands.
 */
@Composable
private fun Level(icon: ImageVector, label: String, value: Int, dim: Boolean = false,
                  iconLabel: String? = null, onIcon: (() -> Unit)? = null, onChange: (Int) -> Unit) {
    var dragging by remember { mutableStateOf(false) }
    var local by remember { mutableFloatStateOf(value.toFloat()) }
    if (!dragging) local = value.toFloat()
    var lastSent by remember { mutableIntStateOf(-1) }
    var w by remember { mutableIntStateOf(1) }
    val haptic = LocalHapticFeedback.current
    // the gesture handlers outlive recompositions (stats every 2 s): they read the newest callbacks
    val change by rememberUpdatedState(onChange)
    val iconTap by rememberUpdatedState(onIcon)
    fun set(v: Float, final: Boolean = false) {
        local = v.coerceIn(0f, 100f)
        val i = local.toInt()
        if (final || kotlin.math.abs(i - lastSent) >= 2) { lastSent = i; change(i) }
    }
    val iconEnd = with(androidx.compose.ui.platform.LocalDensity.current) { 52.dp.toPx() }
    val frac = local / 100f
    val shape = RoundedCornerShape(Orbit.Radius)
    Box(
        Modifier.fillMaxWidth().height(54.dp).clip(shape).background(Orbit.Surface).border(1.dp, Orbit.Line, shape)
            .onSizeChanged { w = it.width.coerceAtLeast(1) }
            .pointerInput(Unit) {
                detectHorizontalDragGestures(
                    onDragStart = { dragging = true },
                    onDragEnd = { dragging = false; set(local, final = true) },
                    onDragCancel = { dragging = false; set(local, final = true) },
                ) { ch, dx -> ch.consume(); set(local + dx / w * 100f) }
            }
            .pointerInput(Unit) {
                detectTapGestures { o ->
                    haptic.performHapticFeedback(HapticFeedbackType.VirtualKey)
                    val t = iconTap
                    if (t != null && o.x < iconEnd) t() else set(o.x / w * 100f, final = true)
                }
            }
            .semantics(mergeDescendants = true) {
                contentDescription = label
                progressBarRangeInfo = ProgressBarRangeInfo(local, 0f..100f)
                setProgress { set(it, final = true); true }
                if (onIcon != null) onClick(iconLabel) { onIcon(); true }
            },
    ) {
        @Composable
        fun ink(m: Modifier, on: Color, off: Color) = Row(m.fillMaxHeight().padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, Modifier.size(22.dp), tint = on)
            Text(label, Modifier.padding(start = 12.dp).weight(1f), color = on, style = MaterialTheme.typography.titleSmall, maxLines = 1)
            Text("${local.toInt()}%", fontFamily = Orbit.Mono, color = off, style = MaterialTheme.typography.labelMedium, maxLines = 1)
        }
        val full = with(androidx.compose.ui.platform.LocalDensity.current) { w.toDp() }
        ink(Modifier.fillMaxWidth(), Orbit.Text, Orbit.Dim)
        // the same words in dark ink, cut to the light fill: the colour flips exactly at the fill's edge
        Box(Modifier.fillMaxHeight().fillMaxWidth(frac).clipToBounds().background(if (dim) Orbit.Dim else Orbit.Text)) {
            ink(Modifier.wrapContentWidth(Alignment.Start, unbounded = true).width(full), Orbit.Navy, Orbit.Navy)
        }
    }
}

/** The laptop's player (Spotify, a browser tab, mpv…): always here, so the controls are where you expect them.
 *  Tapped, it grows into the full player (seeking, lyrics). */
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
    var full by remember { mutableStateOf(false) }
    var at by remember { mutableStateOf(androidx.compose.ui.geometry.Rect.Zero) }
    if (full) LaptopPlayer(m, art, at, { a, ms ->
        haptic.performHapticFeedback(HapticFeedbackType.VirtualKey)
        OrbitLink.send(JSONObject().put("t", "media").put("player", player).put("a", a).apply { if (a == "seek") put("ms", ms) })
    }) { full = false }
    Tile(Modifier.fillMaxWidth().onGloballyPositioned { at = androidx.compose.ui.geometry.Rect(it.positionOnScreen(), it.size.toSize()) },
        "Open the player", { full = true }) {
        Column {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(44.dp).clip(RoundedCornerShape(10.dp)).background(Orbit.SurfaceHigh), contentAlignment = Alignment.Center) {
                    val a = art
                    if (a != null) Image(a.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                    else Icon(Icons.Rounded.MusicNote, null, tint = Orbit.Dim)
                }
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text(if (has) m!!.optString("title") else "Nothing playing", style = MaterialTheme.typography.titleSmall,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(if (has) m!!.optString("artist").ifEmpty { player.removePrefix("org.mpris.MediaPlayer2.").substringBefore('.') }
                        else "Play something on the laptop", color = Orbit.Dim, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.labelMedium)
                }
                IconButton(onClick = { act("Previous") }, enabled = has, modifier = Modifier.size(40.dp)) {
                    Icon(Icons.Rounded.SkipPrevious, "Previous")
                }
                Box(Modifier.size(40.dp).clip(CircleShape).background(if (has) Orbit.Text else Orbit.SurfaceHigh)
                    .clickable(enabled = has, onClickLabel = "Play or pause") { act("PlayPause") },
                    contentAlignment = Alignment.Center) {
                    Icon(if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play or pause",
                        tint = if (has) Orbit.Navy else Orbit.Dim)
                }
                IconButton(onClick = { act("Next") }, enabled = has, modifier = Modifier.size(40.dp)) {
                    Icon(Icons.Rounded.SkipNext, "Next")
                }
            }
            val len = m?.optLong("len") ?: 0L
            if (has && len > 0) {
                Spacer(Modifier.height(10.dp))
                Bar(m!!.optLong("pos").toFloat() / len, Orbit.Text)
            }
        }
    }
}

/** Notes shared with the laptop, opened from the note icon in the top bar. */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun NotesSheet(close: () -> Unit) = androidx.compose.material3.ModalBottomSheet(onDismissRequest = close,
    containerColor = Orbit.Surface) {
    Box(Modifier.padding(horizontal = 12.dp).padding(bottom = 24.dp)) { Notepad() }
}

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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.semantics.onClick
import org.json.JSONObject

private val LID = RoundedCornerShape(topStart = 10.dp, topEnd = 10.dp, bottomStart = 2.dp, bottomEnd = 2.dp)

/**
 * The laptop itself, showing the wallpaper that's on its screen right now. When the laptop turns the
 * second screen on, a phone swoops in on the side it's arranged on; tap it to use this phone as that screen.
 */
@Composable
fun LaptopDrawing(model: String, screenOn: Boolean, openScreen: () -> Unit) {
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
            if (model.isNotEmpty()) Text(model, color = Orbit.Text.copy(alpha = .66f), style = MaterialTheme.typography.labelMedium,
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
    Laptop(width, wall, isPc(stats), Modifier
        .onGloballyPositioned { bounds = it.boundsInRoot() }
        .graphicsLayer { alpha = if (OrbitMenu.visible) 0f else 1f }  // the menu draws it while open
        .clickable(onClickLabel = "Show your devices") {
            haptic.performHapticFeedback(HapticFeedbackType.ContextClick)
            val online = state == LinkState.Online
            val cpu = stats?.optInt("cpu") ?: 0
            val kind = if (isPc(stats)) "desktop" else "laptop"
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
private fun Laptop(width: androidx.compose.ui.unit.Dp, wall: android.graphics.Bitmap?, pc: Boolean, modifier: Modifier = Modifier) {
    val metal = Brush.verticalGradient(listOf(Color(0xFFC9CCD1), Color(0xFF9A9EA5)))
    Column(modifier.width(width / .86f), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.width(if (pc) width * .93f else width).aspectRatio(if (pc) 16f / 9.4f else 16f / 10f).clip(LID).background(Color(0xFF0B0C0D))
                .border(1.dp, Color(0xFF3A3D42), LID).padding(6.dp),
        ) {
            val shape = RoundedCornerShape(4.dp)
            if (wall != null) Image(wall.asImageBitmap(), "The computer's wallpaper", Modifier.fillMaxSize().clip(shape),
                contentScale = ContentScale.Crop)
            else Box(Modifier.fillMaxSize().clip(shape).background(Orbit.SurfaceHigh))
        }
        if (pc) {  // a monitor on its stand
            Box(Modifier.width(width * .16f).height(width * .052f).background(Brush.verticalGradient(listOf(Color(0xFF6C7077), Color(0xFFA9ADB3)))))
            Box(Modifier.width(width * .36f).height(6.dp).clip(RoundedCornerShape(topStart = 4.dp, topEnd = 4.dp, bottomStart = 2.dp, bottomEnd = 2.dp)).background(metal))
        } else Box(
            Modifier.fillMaxWidth().height(9.dp)
                .clip(RoundedCornerShape(topStart = 2.dp, topEnd = 2.dp, bottomStart = 9.dp, bottomEnd = 9.dp))
                .background(metal),
            contentAlignment = Alignment.TopCenter,
        ) {
            Box(Modifier.width(44.dp).height(4.dp).clip(RoundedCornerShape(bottomStart = 5.dp, bottomEnd = 5.dp))
                .background(Color(0xFF7E828A)))
        }
    }
}

/** A desktop computer rather than a laptop? The computer says; an older one is guessed by its battery. */
fun isPc(st: org.json.JSONObject?) = st != null && if (st.has("kind")) st.optString("kind") == "desktop" else st.isNull("battery")

@Composable
fun Bar(frac: Float, color: Color) = Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(Orbit.Line)) {
    Box(Modifier.fillMaxWidth(frac.coerceIn(0f, 1f)).height(4.dp).clip(CircleShape).background(color))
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

/** Notes shared with the laptop; `start`: one note (or a new id) opened straight away. */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun NotesSheet(start: String? = null, close: () -> Unit) = androidx.compose.material3.ModalBottomSheet(onDismissRequest = close,
    containerColor = Orbit.Surface) {
    Box(Modifier.padding(horizontal = 12.dp).padding(bottom = 24.dp)) { Notepad(start) }
}

package local.orbit

import android.content.pm.ActivityInfo
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Draw
import androidx.compose.material.icons.rounded.Redo
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Undo
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import org.json.JSONObject

/** The laptop screen's shape (width / height), by the same rule as desktop/orbitd.py screen_aspect.
 *  mons: (mode like "1920x1080@60", enabled, internal) for each screen. */
fun screenAspect(mons: List<Triple<String, Boolean, Boolean>>): Float {
    val on = mons.filter { it.second && it.first.isNotEmpty() }
    val m = on.firstOrNull { it.third } ?: on.firstOrNull() ?: return 16f / 9f
    val wh = m.first.substringBefore("@").split("x").mapNotNull { it.toIntOrNull() }
    return if (wh.size == 2 && wh[0] > 0 && wh[1] > 0) wh[0].toFloat() / wh[1] else 16f / 9f
}

fun screenAspect(stats: JSONObject?): Float {
    val a = stats?.optJSONArray("monitors") ?: return 16f / 9f
    return screenAspect((0 until a.length()).map { a.getJSONObject(it) }
        .map { Triple(it.optString("mode"), it.optBoolean("enabled"), it.optBoolean("internal")) })
}

/** A spot on the laptop's screen for its tablet (desktop/orbitd.py PEN_MAX). */
fun penAxis(f: Float) = (f.coerceIn(0f, 1f) * 32767).toInt()

/** One pen message for the laptop's tablet (desktop/orbitd.py pen_events). */
fun penMessage(fx: Float, fy: Float, pressure: Float, state: String, eraser: Boolean, button: Boolean): JSONObject =
    JSONObject().put("t", "pen").put("s", state).put("x", penAxis(fx)).put("y", penAxis(fy))
        .put("p", Math.round(pressure.coerceIn(0f, 1f) * 1000) / 1000.0)
        .apply { if (eraser) put("r", true); if (button) put("b", true) }

val EraserIcon = ImageVector.Builder("Eraser", 24.dp, 24.dp, 24f, 24f).path(fill = SolidColor(Color.Black)) {
    moveTo(15.2f, 3.6f); arcToRelative(2f, 2f, 0f, false, true, 2.8f, 0f); lineToRelative(3.4f, 3.4f)
    arcToRelative(2f, 2f, 0f, false, true, 0f, 2.8f); lineTo(12f, 19.2f); horizontalLineToRelative(7f)
    arcToRelative(1f, 1f, 0f, false, true, 0f, 2f); horizontalLineTo(8.5f); arcToRelative(2f, 2f, 0f, false, true, -1.4f, -0.6f)
    lineTo(3.6f, 17.1f); arcToRelative(2f, 2f, 0f, false, true, 0f, -2.8f); close()
    moveTo(9.6f, 10.3f); lineToRelative(-4.6f, 4.6f); lineToRelative(3.5f, 3.5f); lineToRelative(4.6f, -4.6f); close()
}.build()

/** The full-screen pages (pen, board, desk) open with a zoom, as a card opening, instead of the system's slide. */
fun ComponentActivity.zoomInAndOut() {
    if (android.os.Build.VERSION.SDK_INT >= 34) {
        overrideActivityTransition(android.app.Activity.OVERRIDE_TRANSITION_OPEN, R.anim.orbit_zoom_in, 0)
        overrideActivityTransition(android.app.Activity.OVERRIDE_TRANSITION_CLOSE, 0, R.anim.orbit_zoom_out)
    } else @Suppress("DEPRECATION") overridePendingTransition(R.anim.orbit_zoom_in, 0)
}

/** The phone as a drawing tablet for the laptop: sideways, full screen, the box is the laptop's screen at its shape.
 *  A stylus hovering moves the pointer; touching draws with its pressure; its eraser end erases. */
class PenActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Orbit.load(this)
        zoomInAndOut()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        setContent {
            OrbitTheme {
                var mode by remember { mutableStateOf(intent.getStringExtra("mode") ?: "Pen") }
                androidx.compose.animation.Crossfade(mode, label = "pen or board") { m ->
                    if (m == "Board") BoardScreen(::finish) { mode = it } else PenScreen(::finish) { mode = it }
                }
            }
        }
    }

    override fun onStart() { super.onStart(); Watching.start(this) }
    override fun onStop() { Watching.stop(); super.onStop() }

    override fun onPause() {
        super.onPause()
        OrbitLink.send(penMessage(0f, 0f, 0f, "out", false, false))  // the pen leaves the laptop's glass too
    }
}

private fun key(k: String, vararg mods: String) =
    OrbitLink.send(JSONObject().put("t", "key").put("k", k).put("mods", org.json.JSONArray(mods.toList())))

@Composable
private fun PenScreen(close: () -> Unit, mode: (String) -> Unit) {
    val stats by OrbitLink.stats.collectAsState()
    val aspect = screenAspect(stats)
    var eraser by remember { mutableStateOf(false) }
    var penOnly by remember { mutableStateOf(false) }
    var sawPen by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxSize().background(Orbit.Navy).padding(start = 30.dp, end = 14.dp, top = 12.dp, bottom = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Column(Modifier.fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(7.dp, Alignment.CenterVertically)) {
            RailKey(Icons.Rounded.Undo, "Undo") { key("Z", "ctrl") }
            RailKey(Icons.Rounded.Redo, "Redo") { key("Z", "ctrl", "shift") }
            RailKey(Icons.Rounded.Draw, "Pen", on = !eraser) { eraser = false }
            RailKey(EraserIcon, "Eraser", on = eraser) { eraser = true }
            RailKey(Icons.Rounded.Remove, "Smaller brush") { key("LEFTBRACE") }
            RailKey(Icons.Rounded.Add, "Bigger brush") { key("RIGHTBRACE") }
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PadModes("Pen") { if (it == "Touchpad") close() else mode(it) }
                Spacer(Modifier.weight(1f))
                if (sawPen) Seg(if (penOnly) "Pen only" else "Pen and fingers", penOnly, chip = true) { penOnly = !penOnly }
            }
            Box(Modifier.weight(1f).fillMaxSize().clip(RoundedCornerShape(16.dp)).background(Orbit.Surface)
                .border(1.dp, Orbit.Line, RoundedCornerShape(16.dp)), contentAlignment = Alignment.Center) {
                Box(Modifier.padding(11.dp).aspectRatio(aspect, matchHeightConstraintsFirst = true)
                    .clip(RoundedCornerShape(8.dp)).background(Orbit.Navy).border(1.5.dp, Orbit.Line, RoundedCornerShape(8.dp))
                    .semantics { contentDescription = "Drawing area: the computer's screen" }
                    .pointerInput(penOnly, eraser) {
                        awaitPointerEventScope {
                            while (true) {
                                val ev = awaitPointerEvent()
                                val pen = ev.changes.firstOrNull { it.type == PointerType.Stylus || it.type == PointerType.Eraser }
                                if (pen != null) sawPen = true
                                // pen only: a palm resting on the glass is ignored
                                val c = pen ?: ev.changes.firstOrNull().takeIf { !penOnly } ?: continue
                                val isPen = c.type != PointerType.Touch
                                val state = when {
                                    ev.type == PointerEventType.Exit -> "out"
                                    c.pressed -> "down"
                                    isPen -> "hover"
                                    else -> "out"  // a lifted finger can't hover
                                }
                                val erase = eraser || c.type == PointerType.Eraser
                                val side = ev.buttons.isSecondaryPressed  // the stylus's side button
                                // shortcut: fingers draw at a steady medium pressure; their contact size is too rough to use
                                fun press(p: Float) = if (isPen) p else .6f
                                for (h in c.historical)  // every sample the screen took, for smooth curves on the laptop
                                    if (c.pressed) OrbitLink.send(penMessage(h.position.x / size.width, h.position.y / size.height,
                                        press(c.pressure), state, erase, side))
                                OrbitLink.send(penMessage(c.position.x / size.width, c.position.y / size.height,
                                    press(c.pressure), state, erase, side))
                                ev.changes.forEach { it.consume() }
                            }
                        }
                    },
                    contentAlignment = Alignment.Center) {
                    Text("Draw here: this box is the computer's screen\nA stylus hovering moves the pointer",
                        color = Orbit.Text.copy(alpha = .3f), style = MaterialTheme.typography.labelMedium,
                        textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                }
            }
        }
    }
}

@Composable
private fun RailKey(icon: ImageVector, label: String, on: Boolean = false, onClick: () -> Unit) {
    val haptic = rememberHaptic()
    Box(Modifier.size(46.dp).clip(RoundedCornerShape(14.dp)).background(if (on) Orbit.Indigo else Orbit.Surface)
        .clickable(onClickLabel = label) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); onClick() }.semantics { contentDescription = label },
        contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = if (on) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(20.dp))
    }
}

/** The Touchpad tab's modes: the touchpad itself, the pen tablet, or the whiteboard. */
@Composable
fun PadModes(current: String, pick: (String) -> Unit) =
    Row(Modifier.clip(RoundedCornerShape(12.dp)).background(Orbit.Surface).padding(3.dp)) {
        for (m in listOf("Touchpad", "Pen", "Board")) Seg(m, m == current, false) { pick(m) }
    }

@Composable
private fun Seg(label: String, on: Boolean, chip: Boolean, onClick: () -> Unit) {
    val haptic = rememberHaptic()
    Text(label, color = if (on) Orbit.Text else Orbit.Dim, style = MaterialTheme.typography.labelLarge,
        modifier = Modifier.clip(RoundedCornerShape(9.dp))
            .background(if (on) (if (chip) Orbit.Surface else Orbit.SurfaceHigh) else Color.Transparent)
            .then(if (chip) Modifier.border(1.dp, Orbit.Line, RoundedCornerShape(9.dp)) else Modifier)
            .clickable { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); onClick() }.padding(horizontal = 12.dp, vertical = 7.dp))
}

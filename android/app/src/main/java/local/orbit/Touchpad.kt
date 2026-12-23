package local.orbit

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Keyboard
import androidx.compose.material.icons.rounded.TouchApp
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.min

/** Pointer gain per dp of finger travel, shaped like libinput's adaptive profile: steady and precise when slow,
 *  rising with speed, capped. v is finger speed in dp per ms; speed is the user's slider (0.4..2). */
fun pointerGain(v: Float, speed: Float): Float = (0.9f + maxOf(0f, v - 0.15f) * 2.2f).coerceAtMost(2.6f) * speed
private const val SCROLL_STEP = 22f // px of finger travel per wheel notch

private fun key(k: String, vararg mods: String) =
    OrbitLink.send(JSONObject().put("t", "key").put("k", k).put("mods", org.json.JSONArray(mods.toList())))

private fun button(b: String, a: String) = OrbitLink.send(JSONObject().put("t", "button").put("b", b).put("a", a))

@Composable
fun TouchpadScreen() {
    val haptic = rememberHaptic()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    // ---- touch surface ----
    val surface: @Composable (Modifier) -> Unit = { m ->
        Box(
            m.clip(RoundedCornerShape(Orbit.Radius * 1.5f)).background(Orbit.Surface)
                .border(1.dp, Orbit.Line, RoundedCornerShape(Orbit.Radius * 1.5f))
                .pointerInput(Unit) {
                    awaitEachGesture {
                        awaitFirstDown(requireUnconsumed = false)
                        val start = System.currentTimeMillis()
                        var fingers = 1
                        var travel = 0f
                        var ax = 0f
                        var ay = 0f
                        var scroll = 0f
                        do {
                            val ev = awaitPointerEvent()
                            val down = ev.changes.filter { it.pressed }
                            fingers = maxOf(fingers, down.size)
                            if (down.size == 1 && fingers == 1) {
                                val c = down[0]
                                val d = c.positionChange()
                                travel += d.getDistance()
                                val dp = d / density // phone pixels are tiny; work in dp like a real touchpad's mm
                                val dt = (c.uptimeMillis - c.previousUptimeMillis).coerceAtLeast(1L).toFloat()
                                val gain = pointerGain(dp.getDistance() / dt, OrbitLink.pointerSpeed.value)
                                ax += dp.x * gain
                                ay += dp.y * gain
                                val ix = ax.toInt()
                                val iy = ay.toInt()
                                if (ix != 0 || iy != 0) {
                                    OrbitLink.send(JSONObject().put("t", "move").put("dx", ix).put("dy", iy))
                                    ax -= ix; ay -= iy
                                }
                            } else if (down.size >= 2) {
                                val dy = down.map { it.positionChange().y }.average().toFloat()
                                travel += abs(dy)
                                scroll += dy
                                while (abs(scroll) >= SCROLL_STEP) {
                                    val notch = if (scroll > 0) 1 else -1 // natural scrolling
                                    OrbitLink.send(JSONObject().put("t", "scroll").put("dy", notch))
                                    scroll -= notch * SCROLL_STEP
                                }
                            }
                            ev.changes.forEach { it.consume() }
                        } while (ev.changes.any { it.pressed })
                        if (travel < 14f && System.currentTimeMillis() - start < 260) {
                            button(if (fingers >= 2) "right" else "left", "click")
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        }
                    }
                },
            contentAlignment = Alignment.Center,
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(Icons.Rounded.TouchApp, null, tint = Orbit.Text.copy(alpha = .25f))
                Text("Move · tap to click\nTwo fingers: scroll · tap for right-click",
                    color = Orbit.Text.copy(alpha = .45f), style = MaterialTheme.typography.labelMedium,
                    textAlign = androidx.compose.ui.text.style.TextAlign.Center)
            }
        }
    }
    // ---- mouse buttons and the keyboard ----
    val controls: @Composable () -> Unit = {
        // ---- mouse buttons: hold to drag ----
        Row(Modifier.fillMaxWidth().height(56.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for ((label, b) in listOf("Left" to "left", "Right" to "right")) {
                Box(
                    Modifier.weight(1f).fillMaxSize().clip(RoundedCornerShape(18.dp)).background(Orbit.Surface)
                        .pointerInput(b) {
                            awaitEachGesture {
                                awaitFirstDown()
                                button(b, "down")
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                do { val e = awaitPointerEvent() } while (e.changes.any { it.pressed })
                                button(b, "up")
                            }
                        },
                    contentAlignment = Alignment.Center,
                ) { Text(label, color = Orbit.Dim) }
            }
        }

        // ---- keyboard: every edit is mirrored to the laptop as you type ----
        var text by remember { mutableStateOf(TextFieldValue("")) }
        OutlinedTextField(
            value = text,
            onValueChange = { new ->
                val old = text.text
                val common = old.commonPrefixWith(new.text).length
                repeat(old.length - common) { key("BACKSPACE") }
                val added = new.text.substring(common)
                if (added.isNotEmpty()) OrbitLink.send(JSONObject().put("t", "text").put("s", added))
                // keep the field short so it never grows into a wall of text
                text = if (new.text.length > 40) TextFieldValue(new.text.takeLast(20), TextRange(20)) else new
            },
            modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(18.dp),
            leadingIcon = { Icon(Icons.Rounded.Keyboard, null) }, placeholder = { Text("Type on the computer") },
            singleLine = true,
        )
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val keys = listOf(
                "Enter" to { key("ENTER") }, "Esc" to { key("ESC") }, "Tab" to { key("TAB") },
                "←" to { key("LEFT") }, "↑" to { key("UP") }, "↓" to { key("DOWN") }, "→" to { key("RIGHT") },
                "Super" to { key("LEFTMETA") }, "Alt+Tab" to { key("TAB", "alt") },
                "Copy" to { key("C", "ctrl") }, "Paste" to { key("V", "ctrl") }, "Undo" to { key("Z", "ctrl") },
                "Close tab" to { key("W", "ctrl") }, "Play/Pause" to { key("PLAYPAUSE") },
            )
            for ((label, fn) in keys) {
                AssistChip(onClick = { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); fn() }, label = { Text(label) }, shape = RoundedCornerShape(12.dp),
                    colors = AssistChipDefaults.assistChipColors(containerColor = Orbit.Surface, labelColor = Orbit.Text),
                    border = null)
            }
        }
    }
    val modes: @Composable () -> Unit = {
        PadModes("Touchpad") { if (it != "Touchpad") ctx.startActivity(android.content.Intent(ctx, PenActivity::class.java).putExtra("mode", it)) }
    }
    // a phone on its side has no height for both: the keys go beside the pad (screen height, so the keyboard coming up changes nothing)
    if (LocalConfiguration.current.screenHeightDp < 500) Row(Modifier.fillMaxSize().padding(12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) { modes(); surface(Modifier.weight(1f).fillMaxWidth()) }
        Column(Modifier.width(300.dp).fillMaxHeight().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) { controls() }
    } else Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        modes()
        surface(Modifier.weight(1f).fillMaxWidth())
        controls()
    }
}

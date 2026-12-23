package local.orbit

import android.os.Handler
import android.os.Looper
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Draw
import androidx.compose.material.icons.rounded.BorderColor
import androidx.compose.material.icons.rounded.Undo
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject

const val BOARD_ASPECT = 1.6f  // 16:10, as desktop/board.py
const val INK = "#ececec"      // "ink": drawn in the text colour, so it shows on a light board too
val BOARD_COLOURS = listOf(INK, "#ff7a45", "#4ade80", "#5b9dff", "#ffd34d")

/** Does an eraser at (x, y), radius r, all 0..1 over the board, touch this stroke? Same rule as desktop/board.py hits. */
fun boardHit(pts: List<FloatArray>, x: Float, y: Float, r: Float) =
    pts.any { (it[0] - x) * (it[0] - x) + ((it[1] - y) / BOARD_ASPECT) * ((it[1] - y) / BOARD_ASPECT) <= r * r }

/** The whiteboard everyone draws on: it lives on the laptop (desktop/orbitd.py board_op); here a copy that follows. */
object WhiteBoard {
    class Stroke(val id: String, val dev: String, val c: String, val w: Float, val marker: Boolean, val pts: MutableList<FloatArray>)

    val strokes = mutableStateListOf<Stroke>()
    var drawn by mutableIntStateOf(0)  // bumps when a stroke grows, so the board redraws
    val mine = mutableSetOf<String>()
    private val main = Handler(Looper.getMainLooper())

    private fun stroke(m: JSONObject) = Stroke(m.optString("id"), m.optString("dev"), m.optString("c", INK),
        m.optDouble("w", 3.0).toFloat(), m.optString("tool") == "marker", points(m.optJSONArray("pts")))

    private fun points(a: JSONArray?) = MutableList(a?.length() ?: 0) { i ->
        val p = a!!.getJSONArray(i)
        floatArrayOf(p.optDouble(0).toFloat(), p.optDouble(1).toFloat(), p.optDouble(2, .5).toFloat())
    }

    fun load() = OrbitLink.request(JSONObject().put("t", "board")) { r ->
        val all = r.optJSONArray("strokes") ?: return@request
        main.post { strokes.clear(); for (i in 0 until all.length()) strokes += stroke(all.getJSONObject(i)); drawn++ }
    }

    /** board_ink / board_erase / board_clear from the laptop or another phone. */
    fun event(m: JSONObject) = main.post {
        if (m.optString("t") != "board_ink") android.util.Log.i("OrbitBoard", m.optString("t"))  // (tools/e2e.py reads it)
        when (m.optString("t")) {
            "board_ink" -> if (m.optString("id") !in mine) {
                val s = strokes.lastOrNull { it.id == m.optString("id") }
                if (s != null) s.pts += points(m.optJSONArray("pts")) else strokes += stroke(m)
            }
            "board_erase" -> {
                val ids = m.optJSONArray("ids")?.let { a -> (0 until a.length()).map { a.optString(it) }.toSet() } ?: emptySet()
                strokes.removeAll { it.id in ids }
            }
            "board_clear" -> strokes.clear()
        }
        drawn++
    }

    fun send(s: Stroke, pts: List<FloatArray>, done: Boolean) = OrbitLink.send(JSONObject().put("t", "board_ink")
        .put("id", s.id).put("dev", s.dev).put("c", s.c).put("w", s.w.toDouble()).put("tool", if (s.marker) "marker" else "pen")
        .put("pts", JSONArray(pts.map { JSONArray(listOf(round4(it[0]), round4(it[1]), round4(it[2]))) })).put("done", done))

    private fun round4(f: Float) = Math.round(f * 10000) / 10000.0
}

private fun colourOf(hex: String) = if (hex == INK) Orbit.Text else Color(android.graphics.Color.parseColor(hex))

/** The phone's side of the whiteboard: sideways, next to the pen tablet (PenActivity). */
@Composable
fun BoardScreen(close: () -> Unit, mode: (String) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val me = remember { android.provider.Settings.Global.getString(ctx.contentResolver, "device_name") ?: android.os.Build.MODEL }
    var tool by remember { mutableStateOf("pen") }
    var colour by remember { mutableStateOf(BOARD_COLOURS[2]) }  // phones start green, the laptop in ink: easy to tell apart
    val link by OrbitLink.state.collectAsState()
    LaunchedEffect(link) { if (link == LinkState.Online) WhiteBoard.load() }  // again after a reconnect: others drew meanwhile
    val haptic = rememberHaptic()
    Row(Modifier.fillMaxSize().background(Orbit.Navy).padding(start = 30.dp, end = 14.dp, top = 12.dp, bottom = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Column(Modifier.fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(7.dp, Alignment.CenterVertically)) {
            BoardKey(Icons.Rounded.Undo, "Undo") { OrbitLink.send(JSONObject().put("t", "board_undo").put("dev", me)) }
            BoardKey(Icons.Rounded.Draw, "Pen", tool == "pen") { tool = "pen" }
            BoardKey(Icons.Rounded.BorderColor, "Marker", tool == "marker") { tool = "marker" }
            BoardKey(EraserIcon, "Eraser", tool == "eraser") { tool = "eraser" }
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PadModes("Board") { if (it == "Touchpad") close() else mode(it) }
                Spacer(Modifier.weight(1f))
                for (c in BOARD_COLOURS) Box(Modifier.size(26.dp).clip(CircleShape)
                    .border(if (c == colour) 2.dp else 0.dp, Orbit.Text, CircleShape).padding(4.dp).clip(CircleShape)
                    .background(colourOf(c)).clickable(onClickLabel = "Colour") { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); colour = c; if (tool == "eraser") tool = "pen" })
            }
            Box(Modifier.weight(1f).fillMaxSize(), contentAlignment = Alignment.Center) {
                Board(Modifier.aspectRatio(BOARD_ASPECT, matchHeightConstraintsFirst = true), me, tool, colour)
            }
        }
    }
}

@Composable
private fun Board(modifier: Modifier, me: String, tool: String, colour: String) {
    val shape = RoundedCornerShape(16.dp)
    Canvas(modifier.clip(shape).background(Orbit.Surface).border(1.dp, Orbit.Line, shape)
        .semantics { contentDescription = "Whiteboard: what you draw shows on the computer" }
        .pointerInput(tool, colour) {
            awaitPointerEventScope {
                while (true) {
                    val down = awaitPointerEvent().changes.firstOrNull { it.pressed } ?: continue
                    fun spot(o: Offset) = floatArrayOf((o.x / size.width).coerceIn(0f, 1f), (o.y / size.height).coerceIn(0f, 1f))
                    fun press(c: androidx.compose.ui.input.pointer.PointerInputChange) =
                        if (c.type == PointerType.Stylus) c.pressure.coerceIn(.05f, 1f) else .5f
                    if (tool == "eraser") {
                        do {
                            val c = awaitPointerEvent().changes.firstOrNull() ?: break
                            val (x, y) = spot(c.position).let { it[0] to it[1] }
                            val ids = WhiteBoard.strokes.filter { boardHit(it.pts, x, y, 14f / size.width) }.map { it.id }
                            if (ids.isNotEmpty()) {
                                WhiteBoard.strokes.removeAll { it.id in ids }
                                OrbitLink.send(JSONObject().put("t", "board_erase").put("ids", JSONArray(ids)))
                            }
                            c.consume()
                        } while (c.pressed)
                        continue
                    }
                    val id = java.util.UUID.randomUUID().toString().replace("-", "").take(16)
                    WhiteBoard.mine += id
                    val s = WhiteBoard.Stroke(id, me, colour, 3f, tool == "marker", mutableListOf(spot(down.position) + press(down)))
                    WhiteBoard.strokes += s
                    val pending = mutableListOf(s.pts[0])
                    var last = System.currentTimeMillis()
                    down.consume()
                    do {
                        val c = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
                        for (o in c.historical.map { it.position } + c.position) {  // every sample: fast lines stay smooth
                            val p = s.pts.last()
                            val q = spot(o) + (if (c.pressed) press(c) else p[2])  // lifting off reads as no pressure
                            if (q[0] != p[0] || q[1] != p[1]) { s.pts += q; pending += q; WhiteBoard.drawn++ }
                        }
                        if (System.currentTimeMillis() - last > 60 && pending.isNotEmpty()) {  // the others see the line grow
                            WhiteBoard.send(s, pending.toList(), false); pending.clear(); last = System.currentTimeMillis()
                        }
                        c.consume()
                    } while (c.pressed)
                    WhiteBoard.send(s, pending.toList(), true)
                }
            }
        }) {
        WhiteBoard.drawn  // read while drawing: every new point (here or from another device) redraws the board
        val k = size.width / 1000f
        val dot = Orbit.Text.copy(alpha = .08f)
        val step = size.width / 60f
        for (i in 1 until 60) for (j in 1 until (60 / BOARD_ASPECT).toInt()) drawCircle(dot, 1f, Offset(i * step, j * step))
        for (s in WhiteBoard.strokes) {
            val col = colourOf(s.c)
            val pts = s.pts
            if (pts.size == 1) { drawCircle(col, s.w * k, Offset(pts[0][0] * size.width, pts[0][1] * size.height)); continue }
            if (s.marker) {  // one see-through path: pieces drawn one by one would darken where they overlap
                val path = Path().apply {
                    moveTo(pts[0][0] * size.width, pts[0][1] * size.height)
                    for (i in 1 until pts.size) lineTo(pts[i][0] * size.width, pts[i][1] * size.height)
                }
                drawPath(path, col.copy(alpha = .35f), style = Stroke(s.w * 4 * k, cap = StrokeCap.Round, join = StrokeJoin.Round))
                continue
            }
            for (i in 1 until pts.size) {
                val a = pts[i - 1]; val b = pts[i]
                drawLine(col, Offset(a[0] * size.width, a[1] * size.height), Offset(b[0] * size.width, b[1] * size.height),
                    maxOf(.6f, s.w * k * (.35f + b[2] * 1.1f)), StrokeCap.Round)
            }
        }
    }
}

@Composable
private fun BoardKey(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, on: Boolean = false, onClick: () -> Unit) {
    val haptic = rememberHaptic()
    Box(Modifier.size(46.dp).clip(RoundedCornerShape(14.dp)).background(if (on) Orbit.Indigo else Orbit.Surface)
        .clickable(onClickLabel = label) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); onClick() }.semantics { contentDescription = label },
        contentAlignment = Alignment.Center) {
        androidx.compose.material3.Icon(icon, null, tint = if (on) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(20.dp))
    }
}

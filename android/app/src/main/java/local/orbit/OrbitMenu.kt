package local.orbit

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.sp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/*
 * The orbit menu, as on the computer (desktop/orbitmenu.py): the device in your hand is the sun, every
 * other device a planet on its own orbit, always slowly going round. Tap the laptop on Home and it flies
 * out to its orbit; swipe to swing the view round to another device; tap one to pick it.
 */

/** One device in the menu. kind: phone, laptop or desktop. A phone is drawn in its own design. */
class OrbitDevice(val name: String, val kind: String, val online: Boolean, val status: String, val screen: ImageBitmap?,
                  val design: PhoneDesign = PhoneDesign.of("", name))

/**
 * How a phone looks from the front: corner roundness (of its width), camera cut-out (island, notch, waterdrop,
 * hole, hole-left or none) and a Home button. The same rules as desktop/phones.py; keep the two in step.
 */
class PhoneDesign(val corner: Float, val cut: String, val home: Boolean = false) {
    companion object {
        fun of(maker: String, model: String): PhoneDesign {
            var mk = maker.trim().lowercase()
            val md = model.trim().lowercase()
            if (mk.isEmpty() && md.isNotEmpty()) mk = md.substringBefore(' ')
            return when {
                mk == "apple" || md.startsWith("iphone") -> iphone(md)
                mk == "google" || md.startsWith("pixel") -> PhoneDesign(.16f, "hole")
                mk == "samsung" || md.startsWith("sm-") || md.startsWith("galaxy") -> PhoneDesign(
                    if (Regex("sm-s9\\d8|sm-g998").containsMatchIn(md) || "ultra" in md) .05f else .12f,
                    if (Regex("sm-a[01]").containsMatchIn(md)) "waterdrop" else "hole")
                mk == "motorola" || md.startsWith("moto") -> PhoneDesign(if ("edge" in md) .17f else .13f, "hole")
                mk == "oneplus" -> PhoneDesign(.15f,
                    if (Regex("oneplus (8|9|10|11|12)\\b|cph2(4|5[0-8])").containsMatchIn(md)) "hole-left" else "hole")
                mk == "nothing" -> PhoneDesign(.14f,
                    if (Regex("phone \\(?[12]\\)?$|^a06[35]$").containsMatchIn(md)) "hole-left" else "hole")
                else -> PhoneDesign(.145f, "hole")
            }
        }

        private fun iphone(md: String): PhoneDesign {
            val id = Regex("iphone(\\d+),(\\d+)").matchEntire(md.replace(" ", ""))
            val gen: String = if (id != null) {
                val (a, b) = id.destructured.toList().map { it.toInt() }
                when {
                    a to b in setOf(12 to 8, 14 to 6) -> "se"
                    a == 17 && b == 5 -> "16e"
                    else -> mapOf(10 to "x", 11 to "xs", 12 to "11", 13 to "12", 14 to "13",
                        15 to if (b in 2..3) "14pro" else "14", 16 to if (b in 1..2) "15pro" else "15", 17 to "16",
                        18 to "17")[a] ?: "16"
                }
            } else {
                val m = Regex("iphone\\s*(se|x[sr]?|\\d+e?)\\s*(pro|plus|max|mini|air)?").find(md)
                when {
                    md.startsWith("iphone air") -> "17"
                    m == null -> "16"
                    m.groupValues[1] == "se" -> "se"
                    else -> m.groupValues[1] + if (m.groupValues[2] == "pro") "pro" else ""
                }
            }
            if (gen == "se") return PhoneDesign(.13f, "none", home = true)
            val num = Regex("^\\d+").find(gen)?.value?.toInt() ?: 10
            val island = gen != "16e" && (num >= 15 || (num == 14 && gen.endsWith("pro")))
            return PhoneDesign(.17f, if (island) "island" else "notch")
        }
    }
}

/** A damped spring in closed form, so every frame is exact. */
internal class Spring(val from: Float, val to: Float, val t0: Double, val w: Double = 15.0, val z: Double = .8) {
    fun value(t: Double): Float {
        val dt = t - t0
        if (dt <= 0) return from
        val x0 = (from - to).toDouble()
        val wd = w * sqrt(1 - z * z)
        return (to + exp(-z * w * dt) * (x0 * cos(wd * dt) + z * w * x0 / wd * sin(wd * dt))).toFloat()
    }
}

internal const val YEAR = 24.0      // seconds for the innermost planet to go round once; outer ones are slower
internal const val CAM_PITCH = .42  // how far above the orbits' plane the view looks from
internal const val CAM_DIST = 9.0   // camera distance in orbit units: smaller = stronger perspective
private const val SUN_SCALE = 1.15f

internal fun orbitSpeed(i: Int) = 2 * PI / YEAR / (1 + i * .55).pow(1.5)  // Kepler: inner planets lap outer ones
internal fun startAngle(i: Int) = PI / 2 + i * 2.39996                     // golden angle: never lined up
internal fun orbitRadius(i: Int) = 2.4 + .7 * i
internal fun facing(theta: Double) = -PI / 2 - theta                       // the yaw that puts theta in front

/** A point on an orbit (radius r, angle theta) in camera space for a view at (yaw, pitch); z > 0 is beyond the sun. */
internal fun view(theta: Double, r: Double, yaw: Double, pitch: Double): DoubleArray {
    val x = r * cos(theta)
    val z = r * sin(theta)
    val x2 = x * cos(yaw) - z * sin(yaw)
    val z2 = x * sin(yaw) + z * cos(yaw)
    return doubleArrayOf(x2, z2 * sin(pitch), z2 * cos(pitch))
}

// drawn sizes at scale 1 (dp), centred on the origin
private val SIZE = mapOf("phone" to Size(66f, 142f), "laptop" to Size(162f, 104f), "desktop" to Size(150f, 118f))

object OrbitMenu {
    var open by mutableStateOf(false); private set
    /** True from opening until it has folded away again: the card hides its own model meanwhile. */
    var visible by mutableStateOf(false); internal set
    internal var sun: OrbitDevice? = null
    internal var planets: List<OrbitDevice> = emptyList()
    internal var origin = Rect.Zero
    internal var picked: OrbitDevice? = null
    internal var onPick: (OrbitDevice) -> Unit = {}

    /** origin: the card's drawing of planets[0], in root pixels; it flies from there to its orbit and back. */
    fun show(sun: OrbitDevice, planets: List<OrbitDevice>, origin: Rect, onPick: (OrbitDevice) -> Unit) {
        if (open || visible) return
        this.sun = sun; this.planets = planets; this.origin = origin; this.onPick = onPick; picked = null
        open = true
    }

    fun close(pick: OrbitDevice? = null) { if (open) { picked = pick; open = false } }
}

private class Motion {
    var openS = Spring(0f, 0f, 0.0)
    var tOpen = 0.0
    var yaw = 0.0
    var camT = 0.0
    var sel = 0
    var dragYaw: Double? = null
    var dragYaw0 = 0.0
    var t = 0.0
    var hits = listOf<Pair<Rect, Int>>()

    fun theta(i: Int, t: Double) = startAngle(i) + orbitSpeed(i) * (t - tOpen)

    /** The view moves only under the finger; otherwise it holds still and the planets go round. */
    fun camera(t: Double, n: Int): Double {
        dragYaw?.let { yaw = it }
        camT = t
        return yaw
    }
}

private fun now() = System.nanoTime() / 1e9

@Composable
fun OrbitMenuLayer() {
    val m = remember { Motion() }
    var frame by remember { mutableLongStateOf(0L) }
    val want = OrbitMenu.open
    val tm = rememberTextMeasurer()
    LaunchedEffect(want) {
        val t = now()
        if (want) {
            m.tOpen = t; m.camT = t; m.sel = 0; m.dragYaw = null
            m.yaw = facing(m.theta(0, t))
            m.openS = Spring(m.openS.value(t), 1f, t, 11.0, .8)
            OrbitMenu.visible = true
        } else if (OrbitMenu.visible) m.openS = Spring(m.openS.value(t), 0f, t, 15.0, .92)
        while (OrbitMenu.visible) {
            withFrameNanos { }
            m.t = now()
            frame++
            if (!want && abs(m.openS.value(m.t)) < .02f) {  // folded: hand back to the page
                OrbitMenu.visible = false
                OrbitMenu.picked?.let { OrbitMenu.onPick(it) }
            }
        }
    }
    BackHandler(enabled = OrbitMenu.open) { OrbitMenu.close() }
    if (!OrbitMenu.visible) return
    val look = Orbit.look
    val planets = OrbitMenu.planets
    Canvas(
        Modifier.fillMaxSize()
            .pointerInput(Unit) {
                detectTapGestures { pos ->
                    if (!OrbitMenu.open) return@detectTapGestures
                    val i = m.hits.lastOrNull { it.first.contains(pos) }?.second
                    if (i != null) { m.sel = i; OrbitMenu.close(OrbitMenu.planets[i]) } else OrbitMenu.close()
                }
            }
            .pointerInput(Unit) {
                detectHorizontalDragGestures(
                    onDragStart = { m.dragYaw0 = m.yaw; m.dragYaw = m.yaw },
                    onDragEnd = {
                        // let go: the device nearest the front is the one shown
                        val n = OrbitMenu.planets.size
                        if (n > 0) m.sel = (0 until n).minBy { view(m.theta(it, m.t), 1.0, m.yaw, CAM_PITCH)[2] }
                        m.dragYaw = null
                    },
                    onDragCancel = { m.dragYaw = null },
                ) { change, dx ->
                    change.consume()
                    m.dragYaw = (m.dragYaw ?: m.yaw) + dx * 3.2 / size.width  // the system turns with the finger
                }
            },
    ) {
        frame  // redraw every frame
        val t = m.t
        val p = m.openS.value(t)
        val a = p.coerceIn(0f, 1f)
        val dp = density
        val n = planets.size
        val yaw = m.camera(t, n)
        val cx = size.width / 2
        val cy = size.height * .34f
        val oy = cy + 100 * dp  // the sun stands above its plane so the nearest planet passes below it
        val lens = min(size.width * .46f, size.height * .36f) / orbitRadius(max(n - 1, 0)).toFloat()
        fun project(th: Double, r: Double): FloatArray {
            val v = view(th, r, yaw, CAM_PITCH)
            val s = (CAM_DIST / (CAM_DIST + v[2])).toFloat()
            return floatArrayOf(cx + v[0].toFloat() * lens * s, oy - v[1].toFloat() * lens * s, s, v[2].toFloat())
        }
        drawRect(look.bg.copy(alpha = a))

        // orbits: the stretches beyond the sun, then (after it) those on this side
        val back = Path(); val front = Path()
        for (i in 0 until n) {
            val r = orbitRadius(i) * a
            var prev: Float? = null
            for (k in 0..128) {
                val q = project(k * 2 * PI / 128, r)
                val path = if (q[3] >= 0) back else front
                if (prev == null || (prev >= 0) != (q[3] >= 0)) path.moveTo(q[0], q[1]) else path.lineTo(q[0], q[1])
                prev = q[3]
            }
        }
        val orbitStroke = Stroke(1.2f * dp)

        class P(val i: Int, val d: OrbitDevice, val x: Float, val y: Float, val scale: Float, val alpha: Float, val z: Float)
        val ps = planets.mapIndexed { i, d ->
            var pi = if (OrbitMenu.open) Spring(0f, 1f, m.openS.t0 + .05 * i, 11.0, .74).value(t) else p
            if (i == 0) pi = 1f  // the card's device flies straight from the card to its orbit
            pi = max(-.2f, pi)
            val th = m.theta(i, t) - (1 - pi) * 1.8
            val q = project(th, orbitRadius(i) * max(0f, pi))
            val near = (.5f - q[3] / (2 * orbitRadius(n).toFloat())).coerceIn(0f, 1f)
            var x = q[0]; var y = q[1]
            var scale = .62f * q[2] * (.35f + .65f * pi.coerceIn(0f, 1f))
            var alpha = (.45f + .55f * near) * (pi * 1.4f).coerceIn(0f, 1f)
            var z = q[3]
            if (i == 0) {  // to and from the card
                val o = OrbitMenu.origin
                val f = 1 - a
                x += (o.center.x - x) * f; y += (o.center.y - y) * f
                scale += (o.width / (SIZE.getValue(d.kind).width * dp) - scale) * f
                alpha = max(alpha, 1 - a * .3f); if (f > .3f) z = -99f
            }
            P(i, d, x, y, scale, alpha, z)
        }.sortedByDescending { it.z }

        drawPath(back, look.ink.copy(alpha = .09f * a), style = orbitStroke)
        val hits = mutableListOf<Pair<Rect, Int>>()
        val sunHalf = SIZE.getValue(OrbitMenu.sun?.kind ?: "phone").width * SUN_SCALE * (.6f + .4f * a) * dp / 2
        fun name(pl: P) {  // drawn with its planet, so whatever passes in front covers the name too
            val top = pl.y + SIZE.getValue(pl.d.kind).height * pl.scale * dp / 2 + 8 * dp
            // behind the sun, the name fades with how much of its device is hidden
            val half = SIZE.getValue(pl.d.kind).width * pl.scale * dp / 2
            val hidden = if (pl.z < 0) 0f else (min(pl.x + half, cx + sunHalf) - max(pl.x - half, cx - sunHalf)).coerceAtLeast(0f) / (2 * half)
            val show = 1f - hidden.coerceIn(0f, 1f)
            if (pl.i != m.sel) {
                label(tm, pl.d.name, pl.x, top, TextStyle(fontFamily = look.sans, fontSize = 11.sp, color = look.muted),
                    pl.alpha * .8f * a * show)
                return
            }
            label(tm, pl.d.name, pl.x, top, TextStyle(fontFamily = look.sans, fontSize = 14.sp,
                fontWeight = FontWeight.W600, color = look.ink), a * show)
            val st = tm.measure(pl.d.status, TextStyle(fontFamily = look.mono, fontSize = 10.sp, color = look.muted))
            val sx = pl.x - st.size.width / 2f + 6 * dp
            val sy = top + 22 * dp
            drawText(st, topLeft = Offset(sx, sy), alpha = a * show)
            drawCircle(if (pl.d.online) look.ok else look.muted, 3 * dp, Offset(sx - 9 * dp, sy + st.size.height / 2f), alpha = a * show)
        }
        fun planet(pl: P) {
            val sz = SIZE.getValue(pl.d.kind)
            model(pl.d, pl.x, pl.y, pl.scale * dp, pl.alpha * (if (pl.d.online) 1f else .55f), look)
            hits += Rect(pl.x - sz.width * pl.scale * dp / 2, pl.y - sz.height * pl.scale * dp / 2,
                pl.x + sz.width * pl.scale * dp / 2, pl.y + sz.height * pl.scale * dp / 2) to pl.i
            if (OrbitMenu.open) name(pl)
        }
        ps.filter { it.z >= 0 }.forEach(::planet)
        OrbitMenu.sun?.let { model(it, cx, cy, SUN_SCALE * (.6f + .4f * a) * dp, a, look) }
        drawPath(front, look.ink.copy(alpha = .17f * a), style = orbitStroke)
        ps.filter { it.z < 0 }.forEach(::planet)
        m.hits = hits

        if (!OrbitMenu.open) return@Canvas
        label(tm, "swipe to turn · tap a device · back to close", size.width / 2, size.height - 48 * dp,
            TextStyle(fontFamily = look.sans, fontSize = 11.sp, color = look.muted), .8f * a)
    }
}

private fun DrawScope.label(tm: androidx.compose.ui.text.TextMeasurer, s: String, x: Float, y: Float, style: TextStyle, a: Float) {
    val l = tm.measure(s, style)
    drawText(l, topLeft = Offset(x - l.size.width / 2f, y), alpha = a.coerceIn(0f, 1f))
}

/** A device model centred on (x, y), `k` pixels per unit, in the Graphite look. */
private fun DrawScope.model(d: OrbitDevice, x: Float, y: Float, k: Float, alpha: Float, look: Look) {
    if (k <= .02f || alpha <= .01f) return
    val dark = look.dark
    val body = if (dark) Color(0xFF2A2C30) else Color(0xFFC9C8C2)
    val deck = if (dark) Color(0xFF34363B) else Color(0xFFB9B8B2)
    val rim = if (dark) Color(0xFF3A3D42) else Color(0xFFA9A8A2)
    val canvas = drawContext.canvas
    // far devices fade into the background colour but stay solid, so what's behind them (a name) stays hidden
    canvas.saveLayer(Rect(0f, 0f, size.width, size.height), Paint())
    withTransform({ translate(x, y); scale(k, k, Offset.Zero) }) {
        val shadow = Color.Black.copy(alpha = .22f)
        when (d.kind) {
            "phone" -> {
                val w = 66f; val h = 142f
                val g = d.design
                val r = CornerRadius(g.corner * w)
                drawRoundRect(shadow, Offset(-w / 2, -h / 2 + 7), Size(w, h), r)
                drawRoundRect(Color(0xFF0B0C0D), Offset(-w / 2, -h / 2), Size(w, h), r)
                drawRoundRect(rim, Offset(-w / 2, -h / 2), Size(w, h), r, style = Stroke(1f))
                val bezel = if (g.home) 13f else 3f  // iPhone SE: wide bezels, a Home button below
                val top = -h / 2 + bezel
                screen(d.screen, Rect(-w / 2 + 3, top, w / 2 - 3, h / 2 - bezel), if (g.home) 2f else maxOf(2f, g.corner * w - 2.5f), look)
                when (g.cut) {
                    "island" -> drawRoundRect(Color.Black, Offset(-w * .15f, top + 3), Size(w * .3f, 4.5f), CornerRadius(2.25f))
                    "notch" -> drawRoundRect(Color.Black, Offset(-w * .22f, top - 2), Size(w * .44f, 7f), CornerRadius(2.5f))
                    "waterdrop" -> drawCircle(Color.Black, 2.5f, Offset(0f, top + 1.5f))
                    "hole" -> drawCircle(Color.Black, 2.5f, Offset(0f, top + 7.5f))
                    "hole-left" -> drawCircle(Color.Black, 2.5f, Offset(-w / 2 + 10.5f, top + 7.5f))
                }
                if (g.home) drawCircle(rim, 4.5f, Offset(0f, h / 2 - 6.5f), style = Stroke(.8f))
            }
            "laptop" -> {
                val lw = 150f; val lh = 96f; val top = -52f
                drawRoundRect(shadow, Offset(-lw / 2 - 6, top + lh + 5), Size(lw + 12, 8f), CornerRadius(4f))
                drawRoundRect(body, Offset(-lw / 2, top), Size(lw, lh), CornerRadius(9f))
                drawRoundRect(rim, Offset(-lw / 2, top), Size(lw, lh), CornerRadius(9f), style = Stroke(1f))
                screen(d.screen, Rect(-lw / 2 + 5, top + 5, lw / 2 - 5, top + lh - 7), 5f, look)
                drawRoundRect(deck, Offset(-lw / 2 - 6, top + lh), Size(lw + 12, 8f), CornerRadius(4f))
                drawRect(Color.Black.copy(alpha = .25f), Offset(-14f, top + lh), Size(28f, 2.5f))
            }
            else -> {
                val mw = 150f; val mh = 92f; val top = -59f
                drawRect(deck, Offset(-6f, top + mh), Size(12f, 18f))
                drawRoundRect(deck, Offset(-34f, top + mh + 16), Size(68f, 6f), CornerRadius(3f))
                drawRoundRect(body, Offset(-mw / 2, top), Size(mw, mh), CornerRadius(8f))
                drawRoundRect(rim, Offset(-mw / 2, top), Size(mw, mh), CornerRadius(8f), style = Stroke(1f))
                screen(d.screen, Rect(-mw / 2 + 5, top + 5, mw / 2 - 5, top + mh - 5), 4f, look)
            }
        }
    }
    drawRect(look.bg.copy(alpha = 1f - alpha.coerceIn(0f, 1f)), blendMode = BlendMode.SrcAtop)
    canvas.restore()
}

/** The device's screen: its wallpaper, cropped to fill like the real one, or plain glass. */
private fun DrawScope.screen(img: ImageBitmap?, r: Rect, radius: Float, look: Look) {
    val clip = Path().apply { addRoundRect(RoundRect(r, CornerRadius(radius))) }
    clipPath(clip) {
        if (img == null) { drawRect(if (look.dark) Color(0xFF0D0E10) else Color(0xFF17181A), r.topLeft, r.size); return@clipPath }
        // crop the source to the screen's shape, then draw it to whole pixels of the scaled canvas
        val want = r.width / r.height
        val iw = img.width.toFloat(); val ih = img.height.toFloat()
        val (sw, sh) = if (iw / ih > want) ih * want to ih else iw to iw / want
        val k = 16f  // draw in 1/16-unit steps so rounding to whole numbers doesn't show
        withTransform({ scale(1 / k, 1 / k, Offset.Zero) }) {
            drawImage(img, IntOffset(((iw - sw) / 2).roundToInt(), ((ih - sh) / 2).roundToInt()),
                IntSize(sw.roundToInt(), sh.roundToInt()),
                IntOffset((r.left * k).roundToInt(), (r.top * k).roundToInt()),
                IntSize((r.width * k).roundToInt(), (r.height * k).roundToInt()))
        }
    }
}

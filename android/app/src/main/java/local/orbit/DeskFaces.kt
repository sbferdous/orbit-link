package local.orbit

import android.content.Context
import android.graphics.Bitmap
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.PathMeasure
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.asin
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.tan

// Desk mode's ten clocks. Each is drawn on one canvas from the time and three colours, as often as it needs and no more.

/** The colours a clock is drawn with. */
class Ink(val name: String, val fg: Color, val ac: Color, val bg: Color)

val INKS = listOf(
    Ink("Ember", Color(0xFFF1EFEC), Color(0xFFFF5A1F), Color(0xFF0C0C0D)), Ink("Bone", Color(0xFF1F1D1A), Color(0xFFC8410C), Color(0xFFDDD8CD)),
    Ink("Moss", Color(0xFFDFEACB), Color(0xFF8FBF4D), Color(0xFF0E130C)), Ink("Tide", Color(0xFFD9ECF5), Color(0xFF4FB0DC), Color(0xFF0A1218)),
    Ink("Rose", Color(0xFFF7DFE3), Color(0xFFF0617F), Color(0xFF170C10)), Ink("Brass", Color(0xFFF3E3BD), Color(0xFFD9A02B), Color(0xFF12100A)))
val NIGHT = Ink("Night", Color(0xFFFF4A35), Color(0xFFC22A1C), Color.Black)

/** What a clock may show besides the time. */
class DeskFacts(val gauges: List<Triple<String, Float?, String>> = emptyList(), val photo: ImageBitmap? = null, val sun: Pair<Double, Double>? = null)

internal class Now(val ms: Long, val at: ZonedDateTime, val h24: Boolean) {
    val h = at.hour
    val m = at.minute
    val s = at.second + at.nano / 1e9f
    val hour get() = if (h24) h else (h + 11) % 12 + 1
    val hh get() = if (h24) "%02d".format(h) else "$hour"
    val mm get() = "%02d".format(m)
    val day: String get() = at.format(DateTimeFormatter.ofPattern("EEEE, d MMMM", Locale.getDefault()))
}

private const val TAU = (2 * PI).toFloat()
private fun polar(cx: Float, cy: Float, r: Float, a: Float) = Offset(cx + r * sin(a), cy - r * cos(a))
private fun mix(a: Float, b: Float, t: Float) = a + (b - a) * t

/** Text that melts from one value into the next. */
private class Melt { var text = ""; var old = ""; var since = 0L }

internal abstract class Face(val fps: Int) {
    lateinit var tm: TextMeasurer
    lateinit var ink: Ink
    lateinit var facts: DeskFacts
    protected var until = 0L  // something is moving until then: every frame counts
    open fun busy(t: Now) = t.ms < until
    abstract fun DrawScope.paint(t: Now)

    private val melts = HashMap<String, Melt>()

    fun DrawScope.lay(s: AnnotatedString, px: Float, weight: Int = 700, family: FontFamily? = Orbit.look.sans, spacing: Float = 0f, line: Float = 1f, width: Int = Constraints.Infinity) =
        tm.measure(s, TextStyle(fontFamily = family, fontWeight = FontWeight(weight), fontSize = (px / density / fontScale).coerceAtLeast(1f).let { androidx.compose.ui.unit.TextUnit(it, androidx.compose.ui.unit.TextUnitType.Sp) },
            letterSpacing = spacing.em, lineHeight = line.em), constraints = Constraints(maxWidth = width), softWrap = width != Constraints.Infinity)

    /** `s` with its digits' middle at (x + ax × its width…, cy). */
    fun DrawScope.say(s: String, px: Float, x: Float, cy: Float, color: Color, ax: Float = .5f, weight: Int = 700, family: FontFamily? = Orbit.look.sans, spacing: Float = 0f, alpha: Float = 1f) {
        val l = lay(AnnotatedString(s), px, weight, family, spacing)
        drawText(l, color, Offset(x - ax * (l.size.width + spacing * px), cy + .36f * px - l.firstBaseline), alpha = alpha)
    }

    /** The same, melting when `s` changes. `key` names the place. */
    fun DrawScope.melt(key: String, t: Now, s: String, px: Float, x: Float, cy: Float, color: Color, ax: Float = .5f, weight: Int = 700, family: FontFamily? = Orbit.look.sans, spacing: Float = -.055f) {
        val m = melts.getOrPut(key) { Melt().also { it.text = s } }
        if (m.text != s) { m.old = m.text; m.text = s; m.since = t.ms; until = max(until, t.ms + 520) }
        val p = if (m.since == 0L) 1f else ((t.ms - m.since) / 480f).coerceIn(0f, 1f)
        if (p < 1f) translate(top = -.18f * px * p) { scale(1f - .06f * p, Offset(x, cy)) { say(m.old, px, x, cy, color, ax, weight, family, spacing, (1 - p) * (1 - p)) } }
        val q = ((p - .12f) / .88f).coerceIn(0f, 1f)
        translate(top = .10f * px * (1 - q) * (1 - q)) { say(s, px, x, cy, color, ax, weight, family, spacing, q) }
    }

    /** Small print: never under 11 dp. */
    fun DrawScope.small(share: Float) = max(11.dp.toPx(), share)
}

private class Block : Face(20) {
    private val edge = Path()
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h
        val tight = w >= h * 1.2f && w < 430.dp.toPx()
        val px = if (tall) min(.72f * w, .46f * h) else min(.37f * w, (if (tight) .92f else .94f) * h)  // a short one (the shelf) keeps off the date
        if (tall) {
            melt("h", t, t.hh, px, w / 2, h / 2 - px * .45f, ink.fg, spacing = -.065f)
            melt("m", t, t.mm, px, w / 2, h / 2 + px * .45f, ink.ac, spacing = -.065f)
        } else {
            val (a, b) = listOf(t.hh, t.mm).map { lay(AnnotatedString(it), px, spacing = -.065f).size.width.toFloat() }
            val split = w / 2 + (a - b) / 2  // the pair in the middle, whether the hour has one digit or two
            melt("h", t, t.hh, px, split - .022f * w, h / 2, ink.fg, 1f, spacing = -.065f)
            melt("m", t, t.mm, px, split + .022f * w, h / 2, ink.ac, 0f, spacing = -.065f)
        }
        if (!tight) say(t.day, small(if (tall) .041f * w else min(.023f * w, .05f * h)), w / 2, h * .905f, ink.fg, weight = 600)
        val i = 7.dp.toPx()
        edge.reset(); edge.addRoundRect(RoundRect(Rect(i, i, w - i, h - i), CornerRadius((if (tight) 18 else 36).dp.toPx())))
        val len = PathMeasure().run { setPath(edge, false); length }
        if (t.s > .05f) drawPath(edge, ink.ac, style = Stroke(3.dp.toPx(), cap = StrokeCap.Round, pathEffect = PathEffect.dashPathEffect(floatArrayOf(len * t.s / 60, len))))
    }
}

private class Planets : Face(20) {
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val land = w > h * 1.4f; val square = !land && w > h * .8f
        val cx = if (land) w * .70f else w * (if (square) .58f else .5f)
        val cy = if (land) h * .5f else h * (if (square) .38f else .36f)
        val u = min(w, h) * (if (square) .80f else 1f)
        val m = t.m + t.s / 60; val hr = t.h % 12 + m / 60
        val r = floatArrayOf(u * .27f, u * .44f, u * .62f); val a = floatArrayOf(hr / 12 * TAU, m / 60 * TAU, t.s / 60 * TAU); val z = floatArrayOf(u * .040f, u * .026f, u * .012f)
        for (i in 0..2) {
            val col = if (i == 1) ink.ac else ink.fg
            drawCircle(ink.fg, r[i], Offset(cx, cy), .16f, Stroke(1.dp.toPx()))
            val span = floatArrayOf(1.5f, 2.1f, 2.6f)[i]; val n = 40
            for (k in 0 until n) {
                val from = a[i] - span * (k / n.toFloat()) - TAU / 4
                drawArc(col, Math.toDegrees((from - span / n * 1.15f).toDouble()).toFloat(), Math.toDegrees(span / n * 1.15).toFloat(), false, Offset(cx - r[i], cy - r[i]), Size(2 * r[i], 2 * r[i]),
                    (1 - k / n.toFloat()).pow(2) * (if (i == 2) .9f else .75f), Stroke(floatArrayOf(3.4f, 2.6f, 1.6f)[i] * (1 - k / n.toFloat() * .6f) * u / 411))
            }
            val p = polar(cx, cy, r[i], a[i])
            drawCircle(col, z[i], p)
            if (i == 0) {  // the hour planet has a night side
                val ball = Path().apply { addOval(Rect(p, z[0])) }; val dark = Path().apply { addOval(Rect(Offset(p.x + (p.x - cx) * .09f, p.y + (p.y - cy) * .09f), z[0] * 1.05f)) }
                drawPath(Path.combine(androidx.compose.ui.graphics.PathOperation.Intersect, ball, dark), Color.Black, .35f)
            }
        }
        for (i in 0 until 12) drawCircle(ink.fg, u * (if (i % 3 == 0) .0055f else .0035f), polar(cx, cy, r[0] * .80f, i / 12f * TAU), if (i % 3 == 0) .7f else .25f)
        drawCircle(ink.ac, u * (.135f + .006f * sin(t.s * 1.6f)), Offset(cx, cy), .16f)
        drawCircle(Brush.radialGradient(0f to lerp(ink.ac, Color.White, .6f), .35f to ink.ac, 1f to ink.ac, center = Offset(cx - u * .03f, cy - u * .04f), radius = u * .115f), u * .10f, Offset(cx, cy))
        val px = if (w < h) .32f * w else min(.175f * w, .46f * h)
        melt("t", t, "${t.hour}:${t.mm}", px, .055f * w, h * .91f - small(.054f * h) * 1.5f - px * .36f, ink.fg, 0f, spacing = -.06f)
        say(t.day, small(if (w < h) .041f * w else min(.024f * w, .054f * h)), .055f * w, h * .895f, ink.fg, 0f, 600, alpha = .72f)
    }
}

private class Dial : Face(8) {
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val land = w > h
        val m = t.m + t.s / 60; val hr = t.h + m / 60
        val r = if (land) h * 2f else h * .92f
        val cx = if (land) w / 2 else -r + w * .80f; val cy = if (land) h * .13f + r else h * .5f
        val base = if (land) 0f else TAU / 4; val step = if (land) .155f else .205f; val k = (if (land) h else w) / 411
        for (q in -60..60) {
            val v = floor(hr * 12).toInt() + q; val at = v / 12f; val d = (at - hr) * step * 1.55f
            if (abs(d) > 1) continue
            val f = max(0f, 1 - abs(d) / .62f); val big = v.mod(12) == 0; val a = base + d
            drawLine(ink.fg, polar(cx, cy, r, a), polar(cx, cy, r - (if (big) 34 else if (v % 3 != 0) 12 else 20) * k, a), (if (big) 3 else 1.5f).toFloat() * k, alpha = f * if (big) 1f else .42f)
            if (big) {
                val p = polar(cx, cy, r - (if (land) 104 else 92) * k, a); val near = max(0f, 1 - abs(d) / .26f); val hour = Math.floorMod(v / 12, 24)
                rotate(Math.toDegrees(d.toDouble()).toFloat(), p) { say("${if (t.h24) hour else (hour + 11) % 12 + 1}", (82 + near * 22) * k, p.x, p.y, ink.fg, weight = 600, alpha = f * (.35f + .65f * near)) }
            }
        }
        val r2 = r - (if (land) 196 else 178) * k
        for (q in -34..34) {
            val v = floor(m).toInt() + q; val d = (v - m) * .0265f * (if (land) 1f else 1.35f); val a = base + d; val f = max(0f, 1 - abs(d) / .5f)
            if (f == 0f) continue
            val big = v.mod(5) == 0
            drawLine(ink.ac, polar(cx, cy, r2, a), polar(cx, cy, r2 - (if (big) 16 else 9) * k, a), (if (big) 2.4f else 1.3f) * k, alpha = f * if (big) .9f else .35f)
            if (big) { val p = polar(cx, cy, r2 - 38 * k, a); rotate(Math.toDegrees(d.toDouble()).toFloat(), p) { say("%02d".format(v.mod(60)), 22 * k, p.x, p.y, ink.fg, weight = 600, family = Orbit.Mono, alpha = f) } }
        }
        if (land) drawLine(ink.ac, Offset(w / 2, h * .055f), Offset(w / 2, h * .13f + 262 * k), 3.5f * k, StrokeCap.Round)
        else drawLine(ink.ac, Offset(w * .90f, h / 2), Offset(w * .80f - 250 * k, h / 2), 3.5f * k, StrokeCap.Round)
    }
}

private class Flip : Face(1) {
    private class Leaf { var v = ""; var old = ""; var at = 0L }
    private val leaves = List(3) { Leaf() }
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h
        listOf(t.hh, t.mm, "%02d".format(t.at.second)).forEachIndexed { i, s ->
            val l = leaves[i]
            if (l.v != s) { l.old = l.v.ifEmpty { s }; if (l.v.isNotEmpty()) { l.at = t.ms; until = max(until, t.ms + 580) }; l.v = s }
        }
        val cw = if (tall) min(.74f * w, .33f * h) else min(.29f * w, .70f * h); val ch = cw / (if (tall) 1.08f else .94f); val px = cw * (if (tall) .784f else .845f)
        val sw = if (tall) cw * .46f else cw * .45f; val sh = sw / (if (tall) 1.08f else .94f)
        if (tall) {
            val g = .03f * w; val top = (h - 2 * ch - sh - 2 * g) / 2
            leaf(leaves[0], t, Offset((w - cw) / 2, top), cw, ch, px, ink.fg); leaf(leaves[1], t, Offset((w - cw) / 2, top + ch + g), cw, ch, px, ink.fg)
            leaf(leaves[2], t, Offset((w - sw) / 2, top + 2 * (ch + g)), sw, sh, sw * .735f, ink.ac)
        } else {
            val g = .022f * w; val x = (w - 2 * cw - sw - 2 * g) / 2; val y = (h - ch) / 2
            leaf(leaves[0], t, Offset(x, y), cw, ch, px, ink.fg); leaf(leaves[1], t, Offset(x + cw + g, y), cw, ch, px, ink.fg)
            leaf(leaves[2], t, Offset(x + 2 * (cw + g), y + ch - sh), sw, sh, sw * .815f, ink.ac)
        }
    }

    private fun DrawScope.leaf(l: Leaf, t: Now, o: Offset, w: Float, h: Float, px: Float, col: Color) {
        val mid = o.y + h / 2; val e = if (l.at == 0L) 1000f else (t.ms - l.at).toFloat(); val gap = 1.5f.dp.toPx(); val r = CornerRadius(px * .13f)
        fun half(s: String, top: Boolean, fold: Float, shade: Float) = withTransform({ scale(1f, fold.coerceAtLeast(.001f), Offset(o.x, mid)) }) {
            clipRect(o.x, if (top) o.y else mid + gap, o.x + w, if (top) mid - gap else o.y + h) {
                drawRoundRect(lerp(ink.bg, ink.fg, if (top) .11f else .14f), o, Size(w, h), r)
                say(s, px, o.x + w / 2, mid, col, spacing = -.06f)
                if (shade > 0) drawRect(Color.Black, o, Size(w, h), shade) else if (shade < 0) drawRect(Color.White, o, Size(w, h), -shade)
            }
        }
        half(l.v, true, 1f, 0f)
        half(if (e < 555) l.old else l.v, false, 1f, 0f)
        if (e < 230) { val p = (e / 230).pow(2); half(l.old, true, cos(p * PI.toFloat() / 2), .5f * p) }
        else if (e < 555) { val p = 1 - (1 - (e - 230) / 325).pow(3); half(l.v, false, sin(p * PI.toFloat() / 2), -.12f * (1 - p)) }
    }
}

private val GLYPHS = listOf("01110100011001110101110011000101110", "00100011000010000100001000010001110", "01110100010000100010001000100011111", "11111000100010000010000011000101110",
    "00010001100101010010111110001000010", "11111100001111000001000011000101110", "00110010001000011110100011000101110", "11111000010001000100010000100001000",
    "01110100011000101110100011000101110", "01110100011000101111000010001001100")

private class Dots : Face(15) {
    private var glow = FloatArray(0)
    private var shape = 0
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val land = w > h; val cols = if (land) 31 else 15
        val p = if (land) min(w / cols, h / 9) else w / cols  // short: smaller dots, so the seconds keep a row under the digits
        val rows = (h / p + .01f).toInt().coerceAtLeast(1)
        val ox = (w - (cols - 1) * p) / 2; val oy = (h - (rows - 1) * p) / 2
        if (shape != cols * 1000 + rows) { shape = cols * 1000 + rows; glow = FloatArray(cols * rows) }
        val on = ByteArray(cols * rows)
        fun put(c: Char, x0: Int, y0: Int, k: Int = 1) { if (c.isDigit()) GLYPHS[c - '0'].forEachIndexed { i, b -> val x = x0 + i % 5; val y = y0 + i / 5; if (b == '1' && x in 0 until cols && y in 0 until rows) on[y * cols + x] = k.toByte() } }
        val hh = t.hh.padStart(2); val mm = t.mm
        if (land) {
            val y = (rows - 7) / 2; put(hh[0], 2, y); put(hh[1], 8, y); put(mm[0], 18, y); put(mm[1], 24, y)
            if (t.s % 1 < .52f) for (d in listOf(2, 4)) if (y + d in 0 until rows) on[(y + d) * cols + 15] = 2
        } else { val y = (rows - 16) / 2 - if (rows > 24) 3 else 0; put(hh[0], 2, y); put(hh[1], 8, y); put(mm[0], 2, y + 9, 2); put(mm[1], 8, y + 9, 2) }
        for (y in 0 until rows) for (x in 0 until cols) {
            val i = y * cols + x
            glow[i] += ((if (on[i] > 0) 1f else 0f) - glow[i]) * .3f
            val v = glow[i]; val wave = .5f + .5f * sin(x * .42f + y * .3f - t.ms % 389557L / 620f)
            var a = mix(.075f + .05f * wave, .80f + .2f * wave, v); var r = p * mix(.13f, .40f + .035f * wave, v); var c = if (on[i] == 2.toByte()) ink.ac else ink.fg
            if (y == rows - 1 && x / cols.toFloat() <= t.s / 60) { a = .95f; c = ink.ac; r = p * .17f }
            drawCircle(c, r, Offset(ox + x * p, oy + y * p), a)
        }
    }
}

private val NUM = listOf("twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven")
private val PAST = mapOf(5 to "five", 10 to "ten", 15 to "quarter", 20 to "twenty", 25 to "twenty-five", 30 to "half")

/** "It's nearly *quarter* past *ten*": the time the way people say it; the words between stars are the ones that matter. */
internal fun spoken(h: Int, m: Int): String {
    var five = (m / 5f).roundToInt() * 5; var hour = h
    if (five > 30) hour++
    if (five == 60) five = 0
    val pre = when (m % 5) { 0 -> "It’s"; 1, 2 -> "It’s just gone"; else -> "It’s nearly" }
    val name = NUM[hour % 12]
    return if (five == 0) "$pre *$name* o’clock" else if (five <= 30) "$pre *${PAST[five]}* past *$name*" else "$pre *${PAST[60 - five]}* to *$name*"
}

private class Words : Face(1) {
    private var was = ""; private var since = 0L
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h; val s = spoken(t.h, t.m)
        if (s != was) { if (was.isNotEmpty()) { since = t.ms; until = t.ms + 720 }; was = s }
        val text = buildAnnotatedString { s.split("*").forEachIndexed { i, x -> if (i % 2 == 1) withStyle(SpanStyle(ink.ac, fontWeight = FontWeight.Bold)) { append(x) } else append(x) } }
        var px = if (tall) min(.195f * w, .15f * h) else min(.124f * w, .26f * h)
        fun fit() = lay(text, px, 600, spacing = -.045f, line = 1.04f, width = (.88f * w).toInt())
        var l = fit()
        while (l.size.height > h * .72f && px > 8) { px *= .93f; l = fit() }  // the long ones ("twenty-five to eleven") stay clear of the date
        val p = if (since == 0L) 1f else ((t.ms - since) / 700f).coerceIn(0f, 1f)
        drawText(l, ink.fg, Offset(.06f * w, (if (tall) .09f else .10f) * h + 14.dp.toPx() * (1 - p) * (1 - p)), alpha = p)
        say("${t.day} · ${t.hour}:${t.mm}", small(if (tall) .041f * w else min(.024f * w, .054f * h)), .06f * w, h * .895f, ink.fg, 0f, 600, alpha = .75f)
    }
}

internal fun bangla(s: String) = s.map { if (it.isDigit()) "০১২৩৪৫৬৭৮৯"[it - '0'] else it }.joinToString("")

private class Bangla : Face(1) {
    private val days = listOf("সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার")
    private val months = listOf("জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর")
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h
        val part = when (t.h) { in 0..3 -> "রাত"; in 4..5 -> "ভোর"; in 6..11 -> "সকাল"; in 12..14 -> "দুপুর"; in 15..17 -> "বিকাল"; in 18..19 -> "সন্ধ্যা"; else -> "রাত" }
        val px = if (tall) .35f * w else min(.28f * w, .56f * h); val over = if (tall) .11f * w else min(.064f * w, .13f * h)
        val sub = max(12.dp.toPx(), if (tall) .054f * w else min(.036f * w, .076f * h))
        melt("p", t, part, over, w / 2, h / 2 - px * .62f, ink.ac, weight = 600, family = null, spacing = 0f)
        melt("t", t, bangla("${(t.h + 11) % 12 + 1}:${t.mm}"), px, w / 2, h / 2 + px * .04f, ink.fg, family = null, spacing = 0f)
        say("${days[t.at.dayOfWeek.value - 1]}, ${bangla("${t.at.dayOfMonth}")} ${months[t.at.monthValue - 1]}", sub, w / 2, h / 2 + px * .70f, ink.fg, weight = 600, family = null, alpha = .8f)
    }
}

/** Sunrise and sunset in hours of the local day at a place, or null where the sun doesn't rise or set that day (the NOAA formula, good to a minute or two). */
internal fun sunTimes(at: ZonedDateTime, lat: Double, lon: Double): Pair<Double, Double>? {
    val g = 2 * PI / 365 * (at.dayOfYear - 1 + (12 - 12) / 24.0)
    val eq = 229.18 * (.000075 + .001868 * cos(g) - .032077 * sin(g) - .014615 * cos(2 * g) - .040849 * sin(2 * g))
    val dec = .006918 - .399912 * cos(g) + .070257 * sin(g) - .006758 * cos(2 * g) + .000907 * sin(2 * g) - .002697 * cos(3 * g) + .00148 * sin(3 * g)
    val c = cos(Math.toRadians(90.833)) / (cos(Math.toRadians(lat)) * cos(dec)) - tan(Math.toRadians(lat)) * tan(dec)
    if (c !in -1.0..1.0) return null
    val half = Math.toDegrees(acos(c)); val off = at.offset.totalSeconds / 60.0
    fun hours(a: Double) = ((720 - 4 * (lon + a) - eq + off) / 60).mod(24.0)
    return hours(half) to hours(-half)
}

/** Where this phone's time zone is: its main city, so nobody is asked for a location. */
internal fun zonePlace(zones: Sequence<String>, id: String): Pair<Double, Double>? =
    zones.firstOrNull { it.startsWith("$id ") }?.split(" ")?.let { it[1].toDouble() to it[2].toDouble() }

private class Sky : Face(4) {
    private val keys = listOf(0f to (0xFF070A1A to 0xFF141B38), 5f to (0xFF16183A to 0xFF5A3B5E), 6.6f to (0xFF3F4F8C to 0xFFF0936A), 9f to (0xFF3D7FC0 to 0xFFA9D3E6), 13f to (0xFF2F7CC9 to 0xFF9ED2EE),
        16f to (0xFF3D74B4 to 0xFFF0C58D), 17.6f to (0xFF3A3D78 to 0xFFF07C4F), 19f to (0xFF171B3F to 0xFF5A3560), 21f to (0xFF090D22 to 0xFF1A2143), 24f to (0xFF070A1A to 0xFF141B38))
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val x = t.h + t.m / 60f; val sun = facts.sun
        val rise = (sun?.first ?: 6.2).toFloat(); val set = (sun?.second ?: 18.2).toFloat()
        // the colours belong to a day from 6:36 to 17:15: stretch this day's to fit
        fun warp(v: Float) = when { v < rise -> v / rise * 6.6f; v < set -> 6.6f + (v - rise) / (set - rise) * 11f; else -> 17.6f + (v - set) / (24 - set) * 6.4f }
        val z = warp(x).coerceIn(0f, 23.999f); val i = keys.indexOfLast { it.first <= z }; val q = (z - keys[i].first) / (keys[i + 1].first - keys[i].first)
        val top = lerp(Color(keys[i].second.first), Color(keys[i + 1].second.first), q); val low = lerp(Color(keys[i].second.second), Color(keys[i + 1].second.second), q)
        drawRect(Brush.verticalGradient(0f to top, .86f to low))
        val day = x > rise && x < set
        val along = if (day) (x - rise) / (set - rise) else ((if (x < rise) x + 24 else x) - set) / (24 - set + rise)
        val night = if (day) 0f else min((if (x < rise) rise - x else x - set) / 1.4f, 1f)
        if (night > 0) for (k in 0 until 70) { val b = .4f + k % 5 / 6f; drawCircle(Color.White, (1.1f * b + .3f).dp.toPx(), Offset(k * 137.5f % 100 / 100 * w, k * 61.8f % 62 / 100 * h * 1.1f), (night * b * (.6f + .4f * sin(t.ms % 5654867L / 900f + k * 55))).coerceIn(0f, 1f)) }
        val hy = h * .80f; fun at(a: Float) = Offset(mix(w * .08f, w * .92f, a), hy - sin(a * PI.toFloat()) * h * (if (w > h) .62f else .46f))
        val arc = Path().apply { moveTo(at(0f).x, at(0f).y); for (k in 1..50) at(k / 50f).let { lineTo(it.x, it.y) } }
        drawPath(arc, Color.White, .34f, Stroke(2.dp.toPx(), cap = StrokeCap.Round, pathEffect = PathEffect.dashPathEffect(floatArrayOf(2.dp.toPx(), 9.dp.toPx()))))
        val s = at(along); val r = min(w, h) * .062f
        drawCircle(Brush.radialGradient(listOf(if (day) Color(0x8CFFECBE) else Color(0x38DCE4FF), Color.Transparent), s, r * 6), r * 6, s)
        drawCircle(if (day) Color(0xFFFFF1CC) else Color(0xFFE8ECFA), r, s)
        drawPath(Path().apply { moveTo(0f, h); lineTo(0f, hy + 4); cubicTo(w * .22f, hy - h * .05f, w * .36f, hy + h * .05f, w * .56f, hy + h * .01f); cubicTo(w * .74f, hy - h * .04f, w * .86f, hy + h * .02f, w, hy - h * .01f); lineTo(w, h); close() },
            lerp(Color(0xFF0B0F1C), if (day) Color(0xFF24433F) else Color(0xFF10162C), if (day) .8f else .6f))
        val tall = w < h; val px = if (tall) .29f * w else min(.15f * w, .34f * h)
        melt("t", t, "${t.hour}:${t.mm}", px, .05f * w, h * (if (tall) .95f else .93f) - px * .36f, Color.White, 0f)
        val sub = small(if (tall) .041f * w else min(.024f * w, .054f * h))
        val say = if (sun == null) t.day else (if (day) "Sunset" else "Sunrise") + " about " + clock(if (day) set else rise, t.h24)
        if (tall) say(say, sub, .05f * w, h * .08f, Color.White, 0f, 600) else say(say, sub, .95f * w, h * .905f, Color.White, 1f, 600)
    }

    private fun clock(h: Float, h24: Boolean): String { val five = (h * 12).roundToInt() * 5; val a = five / 60 % 24; return "%d:%02d".format(if (h24) a else (a + 11) % 12 + 1, five % 60) }
}

private class Photo : Face(1) {
    private fun hills(vararg p: Float) = Path().apply { moveTo(p[0], p[1]); for (i in 2 until p.size step 2) lineTo(p[i], p[i + 1]); lineTo(200f, 100f); lineTo(-40f, 100f); close() }
    private val far = hills(-40f, 74f, 8f, 58f, 26f, 65f, 48f, 54f, 74f, 67f, 94f, 60f, 124f, 71f, 156f, 57f, 200f, 68f)
    private val near = hills(-40f, 82f, 16f, 69f, 46f, 78f, 84f, 67f, 120f, 80f, 160f, 70f, 200f, 78f)
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h; val px = if (tall) .37f * w else min(.35f * w, .88f * h); val sub = small(if (tall) .041f * w else min(.024f * w, .054f * h))
        val pic = facts.photo
        if (pic != null) {
            val k = max(w / pic.width, h / pic.height); val sw = (w / k).toInt(); val sh = (h / k).toInt()
            drawImage(pic, IntOffset((pic.width - sw) / 2, (pic.height - sh) / 2), IntSize(sw, sh), dstSize = IntSize(ceil(w).toInt(), ceil(h).toInt()))
            drawRect(Brush.verticalGradient(0f to Color.Black.copy(alpha = .30f), .5f to Color.Black.copy(alpha = .08f), 1f to Color.Black.copy(alpha = .45f)))
            melt("t", t, "${t.hour}:${t.mm}", px, w / 2, if (tall) h * .30f else h * .46f, Color.White, spacing = -.065f)
        } else {  // a drawn evening until they pick one; the clock stands behind its hills
            drawRect(Brush.verticalGradient(0f to Color(0xFF33407E), .45f to Color(0xFFA5608F), .8f to Color(0xFFF3A277)))
            melt("t", t, "${t.hour}:${t.mm}", px, w / 2, if (tall) h * .30f else h * .46f, Color(0xFFFFF3E4), spacing = -.065f)
            val k = max(w / 160, h / 100)
            withTransform({ translate((w - 160 * k) / 2, h - 100 * k); scale(k, k, Offset.Zero) }) { drawPath(far, Color(0xFF4C2F56)); drawPath(near, Color(0xFF2C1C3A)) }
        }
        say(t.day, sub, w / 2, h * .92f, Color(0xFFFFE9D6), weight = 600)
    }
}

private class Cockpit : Face(4) {
    private val shown = FloatArray(4) { -1f }
    override fun busy(t: Now) = t.s % 1 < .22f || super.busy(t)
    override fun DrawScope.paint(t: Now) {
        val (w, h) = size
        val tall = w < h; val d = if (tall) min(.80f * w, .5f * h) else min(.88f * h, .44f * w)
        val g = if (tall) min(.33f * w, .19f * h) else min(.17f * w, .37f * h)
        val gx = if (tall) .05f * w else .03f * w; val gy = if (tall) .02f * h else min(.03f * h, .02f * w)
        val grid = 2 * g + gx; val c: Offset; val o: Offset
        if (tall) { val gap = .05f * h; val y = (h - d - gap - 2 * g - gy) / 2; c = Offset(w / 2, y + d / 2); o = Offset((w - grid) / 2, y + d + gap) }
        else { val gap = .06f * w; val x = (w - d - gap - grid) / 2; c = Offset(x + d / 2, h / 2); o = Offset(x + d + gap, (h - 2 * g - gy) / 2) }
        val u = d / 200; val faint = lerp(ink.bg, ink.fg, .45f)
        for (i in 0 until 60) { val b = i % 5 == 0; val a = i / 60f * TAU; drawLine(if (b) ink.fg else faint, polar(c.x, c.y, (if (b) 95 else 93) * u, a), polar(c.x, c.y, (if (b) 84 else 89) * u, a), (if (b) 2.2f else 1f) * u) }
        for ((x, a) in listOf(12 to 0f, 3 to .25f, 6 to .5f, 9 to .75f)) polar(c.x, c.y, 69 * u, a * TAU).let { say("$x", 15 * u, it.x, it.y, ink.fg, weight = 600) }
        val f = t.s % 1; val sec = floor(t.s) - 1 + if (f < .2f) (1 - cos(f / .2f * PI.toFloat() * 1.35f) * exp(-f * 7)).coerceIn(0f, 1.12f) else 1f
        val m = t.m + t.s / 60; val hr = t.h % 12 + m / 60
        drawLine(ink.fg, c, polar(c.x, c.y, 46 * u, hr / 12 * TAU), 6 * u, StrokeCap.Round); drawLine(ink.fg, c, polar(c.x, c.y, 74 * u, m / 60 * TAU), 4 * u, StrokeCap.Round)
        drawLine(ink.ac, polar(c.x, c.y, -16 * u, sec / 60 * TAU), polar(c.x, c.y, 82 * u, sec / 60 * TAU), 1.8f * u, StrokeCap.Round); drawCircle(ink.ac, 4.5f * u, c)
        facts.gauges.take(4).forEachIndexed { i, (label, v, unit) ->
            val at = o + Offset((i % 2) * (g + gx), (i / 2) * (g + gy)); val st = Stroke(.06f * g, cap = StrokeCap.Round); val a = Size(.8f * g, .8f * g); val tl = at + Offset(.1f * g, .1f * g)
            drawArc(lerp(ink.bg, ink.fg, .14f), 135f, 270f, false, tl, a, style = st)
            if (v != null) {
                if (shown[i] < 0) shown[i] = v
                shown[i] += (v - shown[i]) * .2f; if (abs(v - shown[i]) > .5f) until = t.ms + 60
                drawArc(if (i == 1) ink.ac else ink.fg, 135f, 270f * (shown[i] / 100).coerceIn(.01f, 1f), false, tl, a, style = st)
            }
            say(if (v == null) "–" else "${shown[i].roundToInt()}$unit", .245f * g, at.x + g / 2, at.y + .45f * g, ink.fg, weight = 600, family = Orbit.Mono, spacing = -.05f)
            say(label, max(9.dp.toPx(), .105f * g), at.x + g / 2, at.y + .66f * g, ink.fg, weight = 600, alpha = .72f)
        }
    }
}

/** A clock: its id (kept in the settings), its name, and how to make one. */
internal class FaceKind(val id: String, val name: String, val make: () -> Face)

internal val FACES = listOf(FaceKind("block", "Block", ::Block), FaceKind("orbit", "Orbit", ::Planets), FaceKind("drum", "Dial", ::Dial), FaceKind("flip", "Flip", ::Flip), FaceKind("dots", "Dots", ::Dots),
    FaceKind("words", "Words", ::Words), FaceKind("bangla", "বাংলা", ::Bangla), FaceKind("sky", "Sky", ::Sky), FaceKind("photo", "Your photo", ::Photo), FaceKind("gauge", "Cockpit", ::Cockpit))

private val RED by lazy { Paint().apply { colorFilter = ColorFilter.colorMatrix(ColorMatrix(floatArrayOf(.17f, .33f, .06f, 0f, 0f, .03f, .06f, .01f, 0f, 0f, .02f, .04f, .01f, 0f, 0f, 0f, 0f, 0f, 1f, 0f))) } }

@Composable
internal fun DeskClock(kind: FaceKind, ink: Ink, facts: DeskFacts, modifier: Modifier = Modifier) {
    val face = remember(kind.id) { kind.make() }
    val h24 = android.text.format.DateFormat.is24HourFormat(LocalContext.current)
    val tm = rememberTextMeasurer(48)
    var ms by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val info by rememberUpdatedState(facts)
    fun now() = System.currentTimeMillis().let { Now(it, Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()), h24) }
    LaunchedEffect(face) {
        while (true) {
            withFrameNanos { }
            val t = now()
            ms = t.ms
            if (!face.busy(t)) delay(if (face.fps == 1) 1000 - System.currentTimeMillis() % 1000 else 1000L / face.fps)
        }
    }
    val time = now()
    Canvas(modifier.fillMaxSize().semantics { contentDescription = "${kind.name} clock, ${time.hour}:${time.mm}" }) {
        val t = Now(ms, Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault()), h24)
        face.tm = tm; face.ink = ink; face.facts = info
        val picture = ink === NIGHT && (kind.id == "sky" || kind.id == "photo")  // the ones with their own colours turn red as a whole
        if (picture) drawIntoCanvas { it.saveLayer(Rect(Offset.Zero, size), RED) }
        with(face) { paint(t) }
        if (picture) drawIntoCanvas { it.restore() }
    }
}

/** The picture they chose for "Your photo", kept small enough to draw quickly. */
internal object DeskPhoto {
    private fun file(ctx: Context) = java.io.File(ctx.filesDir, "desk-photo.jpg")
    fun load(ctx: Context): ImageBitmap? = file(ctx).takeIf { it.exists() }?.let { android.graphics.BitmapFactory.decodeFile(it.path)?.asImageBitmap() }
    fun save(ctx: Context, uri: android.net.Uri): ImageBitmap? = runCatching {
        val b = android.graphics.ImageDecoder.decodeBitmap(android.graphics.ImageDecoder.createSource(ctx.contentResolver, uri)) { d, i, _ ->
            val k = max(1f, max(i.size.width, i.size.height) / 2400f)
            d.setTargetSize((i.size.width / k).toInt(), (i.size.height / k).toInt()); d.allocator = android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE
        }
        file(ctx).outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 90, it) }
        b.asImageBitmap()
    }.getOrNull()
}

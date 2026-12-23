package local.orbit

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitHorizontalTouchSlopOrCancellation
import androidx.compose.foundation.gestures.horizontalDrag
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.LongState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.exp
import kotlin.math.roundToInt
import kotlin.math.sin

/** How high bar `i` of `n` wants to stand: a low rest, higher up to the level, and a swell round the finger. */
internal fun waveGoal(i: Int, n: Int, level: Float, press: Float, ripple: Float): Float {
    val c = level.coerceIn(0f, 1f) * n
    val d = (i - c + .5f) / (n / 13f)
    return (if (i < c) .40f + ripple else .26f) + press * exp(-d * d) * .60f
}

/**
 * A level drawn as little bars that rise round the finger and settle like a sound wave. Drag anywhere on it, tap to jump
 * there; tapping the icon does `onIcon` (mute). It ticks under the finger every 5%, and pulls like rubber past the ends.
 * `alive`: the bars breathe (while something plays). Otherwise nothing is drawn again once they've settled.
 */
@Composable
fun WaveBar(icon: ImageVector, label: String, value: Int, modifier: Modifier = Modifier, muted: Boolean = false, alive: Boolean = false,
            iconLabel: String? = null, onIcon: (() -> Unit)? = null, onChange: (Int) -> Unit) {
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    var held by remember { mutableStateOf(false) }
    var local by remember { mutableFloatStateOf(value.toFloat()) }
    if (!held) local = value.toFloat()  // the laptop's 2-second stats wait while a finger is on it
    var sent by remember { mutableIntStateOf(-1) }
    val change by rememberUpdatedState(onChange)
    val iconTap by rememberUpdatedState(onIcon)
    fun set(v: Float, final: Boolean = false) {
        val before = (local / 5).roundToInt()
        local = v.coerceIn(0f, 100f)
        val step = (local / 5).roundToInt()
        if (step != before) haptic.performHapticFeedback(if (step % 2 == 0) HapticFeedbackType.SegmentTick else HapticFeedbackType.SegmentFrequentTick)
        val i = local.roundToInt()
        if (final || abs(i - sent) >= 2) { sent = i; change(i) }
    }
    val level by animateFloatAsState(if (muted) 0f else local / 100f, if (held) spring(1f, 3000f) else spring(.8f, 300f), label = "level")
    val pull = remember { Animatable(0f) }
    val h = remember { FloatArray(BARS) { .3f } }
    val v = remember { FloatArray(BARS) }
    var frame by remember { mutableLongStateOf(0L) }
    LaunchedEffect(held, alive, value, muted) {
        var last = 0L
        var still = 0
        var calm = false  // only breathing: 25 pictures a second are plenty
        while (still < 12) {
            if (calm) delay(24)
            withFrameNanos { t ->
            val dt = if (last == 0L) .016f else ((t - last) / 1e9f).coerceIn(0f, .045f)
            last = t
            var moving = held || alive
            calm = alive && !held
            for (i in 0 until BARS) {
                val ripple = if (alive) .05f * sin(t / 4.2e8f + i * .55f) else 0f
                val goal = waveGoal(i, BARS, level, if (held) 1f else 0f, ripple)
                repeat(3) { v[i] += (420 * (goal - h[i]) - 19 * v[i]) * dt / 3; h[i] += v[i] * dt / 3 }
                if (abs(goal - h[i]) > .002f || abs(v[i]) > .02f) { moving = true; if (abs(goal - h[i]) > .03f) calm = false }
            }
            still = if (moving) 0 else still + 1
            frame = t
            }
        }
    }
    Column(modifier.fillMaxWidth().graphicsLayer { translationX = pull.value }
        .semantics(mergeDescendants = true) {
            contentDescription = label
            progressBarRangeInfo = ProgressBarRangeInfo(local, 0f..100f)
            setProgress { set(it, final = true); true }
            if (onIcon != null) onClick(iconLabel) { onIcon(); true }
        }
        .pointerInput(Unit) {
            awaitEachGesture {
                val down = awaitFirstDown()
                held = true
                val w = size.width.toFloat()
                var raw = local
                var edge = false
                val drag = awaitHorizontalTouchSlopOrCancellation(down.id) { c, over -> c.consume(); raw += over / w * 100 }
                if (drag != null) {
                    horizontalDrag(drag.id) { c ->
                        raw += (c.position.x - c.previousPosition.x) / w * 100
                        c.consume()
                        set(raw)
                        val over = (raw - raw.coerceIn(0f, 100f)) / 100 * w
                        if (over != 0f && !edge) haptic.performHapticFeedback(HapticFeedbackType.GestureThresholdActivate)
                        edge = over != 0f
                        val soft = 34.dp.toPx()
                        scope.launch { pull.snapTo(if (over == 0f) 0f else soft * over / (abs(over) + 3 * soft)) }
                    }
                    set(raw, final = true)
                    scope.launch { pull.animateTo(0f, spring(.45f, 420f)) }
                } else if (currentEvent.changes.all { !it.pressed && !it.isConsumed }) {  // a tap, not a swipe that went to someone else
                    val tap = iconTap
                    if (tap != null && down.position.y < 30.dp.toPx() && down.position.x < 130.dp.toPx()) {
                        haptic.performHapticFeedback(HapticFeedbackType.Confirm); tap()
                    } else set(down.position.x / w * 100, final = true)
                }
                held = false
            }
        }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, tint = Orbit.Text.copy(alpha = .8f), modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(9.dp))
            Text(label, Modifier.weight(1f), color = Orbit.Text.copy(alpha = .8f), style = MaterialTheme.typography.labelLarge, maxLines = 1)
            Text(if (muted) "Muted" else "${local.roundToInt()}%", fontFamily = Orbit.Mono, style = MaterialTheme.typography.labelMedium)
        }
        val ink = Orbit.Text
        val head = Orbit.Indigo
        Canvas(Modifier.fillMaxWidth().height(42.dp)) {
            frame  // read here: each step draws again, nothing recomposes
            val gap = 3.dp.toPx()
            val w = (size.width - gap * (BARS - 1)) / BARS
            val c = level.coerceIn(0f, 1f) * BARS
            for (i in 0 until BARS) {
                val top = (h[i].coerceIn(.06f, 1f)) * size.height
                drawRoundRect(if (i >= c) ink.copy(alpha = .17f) else if (i >= ceil(c) - 1) head else ink, Offset(i * (w + gap), size.height - top),
                    Size(w, top), CornerRadius(minOf(w / 2, 3.dp.toPx())))
            }
        }
    }
}

private const val BARS = 44

/** Two to four choices with a thumb that slides to the picked one. */
@Composable
fun SlideSwitch(options: List<Pair<ImageVector, String>>, picked: Int, modifier: Modifier = Modifier, onPick: (Int) -> Unit) {
    val haptic = LocalHapticFeedback.current
    BoxWithConstraints(modifier.fillMaxWidth().height(46.dp).clip(RoundedCornerShape(14.dp)).background(Orbit.Navy.copy(alpha = .45f)).padding(3.dp)) {
        val w = maxWidth / options.size
        val at by animateFloatAsState(picked.coerceAtLeast(0).toFloat(), spring(.72f, 420f), label = "thumb")
        if (picked >= 0) Box(Modifier.width(w).fillMaxHeight().graphicsLayer { translationX = at * size.width }
            .clip(RoundedCornerShape(11.dp)).background(Orbit.Text.copy(alpha = .16f)))
        Row(Modifier.fillMaxSize()) {
            options.forEachIndexed { i, (icon, label) ->
                val on = i == picked
                Row(Modifier.weight(1f).fillMaxHeight().clickable(remember { MutableInteractionSource() }, null, onClickLabel = label) {
                    if (!on) { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); onPick(i) }
                }.semantics { selected = on }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = androidx.compose.foundation.layout.Arrangement.Center) {
                    if (w > 98.dp) {  // no room for both: the word stays
                        Icon(icon, null, tint = if (on) Orbit.Violet else Orbit.Text.copy(alpha = .6f), modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                    }
                    Text(label, color = Orbit.Text.copy(alpha = if (on) 1f else .65f), style = MaterialTheme.typography.labelMedium, maxLines = 1)
                }
            }
        }
    }
}

/** Three lines of the song: the one being sung in front, the others falling back. Long lines shrink, then wrap, never cut. */
@Composable
fun LyricStage(lines: List<Pair<Long, String>>, now: LongState, modifier: Modifier = Modifier) {
    val cur by remember(lines) { derivedStateOf { Lyrics.lineAt(lines, now.longValue + 250).coerceAtLeast(0) } }
    val pos by animateFloatAsState(cur.toFloat(), spring(.8f, 170f), label = "line")
    val measure = rememberTextMeasurer()
    BoxWithConstraints(modifier.fillMaxWidth().clipToBounds()) {
        val rows = if (maxHeight < 84.dp) 1 else 3  // a small phone: just the line being sung
        val row = maxHeight / rows
        val size = with(LocalDensity.current) { minOf(27.sp.value, (row / 1.42f).toSp().value) }
        val style = MaterialTheme.typography.titleLarge.copy(fontSize = size.sp, lineHeight = (size * 1.12f).sp, fontWeight = FontWeight.Bold,
            letterSpacing = (-.4).sp)
        val room = constraints.maxWidth.toFloat()
        for (i in (cur - 2).coerceAtLeast(0)..(cur + 2).coerceAtMost(lines.lastIndex)) key(i) {
            val words = lines[i].second.ifEmpty { "♪" }
            val k = remember(words, room, size) { room / measure.measure(words, style, maxLines = 1, softWrap = false).size.width.coerceAtLeast(1) }
            val fit = if (k >= .64f) k.coerceAtMost(1f) else .62f
            Box(Modifier.fillMaxWidth().height(row).graphicsLayer {
                val d = i - pos
                val a = abs(d)
                translationY = (d + rows / 2) * row.toPx()
                val s = 1f - .2f * a.coerceIn(0f, 1f)
                scaleX = s; scaleY = s
                transformOrigin = TransformOrigin(0f, .5f)
                alpha = if (rows == 1) (1f - a * 1.4f).coerceIn(0f, 1f) else (1f - .6f * a.coerceIn(0f, 1f)) * (1f - (a - 1f) * 1.6f).coerceIn(0f, 1f)
            }, contentAlignment = Alignment.CenterStart) {
                Text(words, style = style.copy(fontSize = (size * fit).sp, lineHeight = (size * fit * 1.12f).sp), maxLines = if (k >= .64f) 1 else 2,
                    overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** Three colours to wash Home with (`px`: 0xAARRGGBB, row by row, `w` wide): a picture's top, whatever in it is least like
 *  that, and its bottom. Deepened for a dark screen, softened for a light one, so text on top stays easy to read. */
internal fun washColours(px: IntArray, w: Int, dark: Boolean): List<Color> {
    val rows = px.size / w
    fun part(x0: Int, x1: Int, y0: Int, y1: Int): Color {
        var r = 0L; var g = 0L; var b = 0L; var n = 0
        for (y in y0 until y1) for (x in x0 until x1) { val p = px[y * w + x]; r += p shr 16 and 255; g += p shr 8 and 255; b += p and 255; n++ }
        return Color((r / n).toInt(), (g / n).toInt(), (b / n).toInt())
    }
    val top = part(0, w, 0, rows / 2)
    val other = px.map { Color(it) }.maxBy { c ->  // far from the top's colour, and colourful itself
        (abs(c.red - top.red) + abs(c.green - top.green) + abs(c.blue - top.blue)) * (.15f + maxOf(c.red, c.green, c.blue) - minOf(c.red, c.green, c.blue))
    }
    return listOf(top, other, part(0, w, rows - maxOf(1, rows / 4), rows)).map { tame((it.red * 255).toInt(), (it.green * 255).toInt(), (it.blue * 255).toInt(), dark) }
}

private fun tame(r: Int, g: Int, b: Int, dark: Boolean): Color {
    val max = maxOf(r, g, b); val min = minOf(r, g, b)
    val d = (max - min).toFloat()
    val hue = when { d == 0f -> 0f; max == r -> 60 * ((g - b) / d).mod(6f); max == g -> 60 * ((b - r) / d + 2); else -> 60 * ((r - g) / d + 4) }
    val sat = if (max == 0) 0f else d / max
    return if (dark) Color.hsv(hue, (sat * 1.25f).coerceAtMost(.62f), .18f + .32f * max / 255f) else Color.hsv(hue, sat * .42f, .92f)
}

/** The colours of a cover or wallpaper, or none. */
@Composable
fun rememberWash(pic: android.graphics.Bitmap?): List<Color>? {
    val dark = Orbit.dark
    return remember(pic, dark) {
        pic?.let {
            val small = android.graphics.Bitmap.createScaledBitmap(it.copy(android.graphics.Bitmap.Config.ARGB_8888, false), 8, 8, true)
            washColours(IntArray(64).also { a -> small.getPixels(a, 0, 8, 0, 0, 8, 8) }, 8, dark)
        }
    }
}

/** Those colours as soft lights behind what's on top, fading to the plain background lower down; a new song fades over. */
@Composable
fun Modifier.wash(colours: List<Color>?): Modifier {
    val bg = Orbit.Navy
    val a by animateColorAsState(colours?.get(0) ?: bg, tween(900), label = "wash a")
    val b by animateColorAsState(colours?.get(1) ?: bg, tween(900), label = "wash b")
    val c by animateColorAsState(colours?.get(2) ?: bg, tween(900), label = "wash c")
    // painted once, small, and stretched: soft lights don't need pixels, and the screen redraws often while music plays
    return drawWithCache {
        val w = 48; val h = (w * size.height / size.width).roundToInt().coerceIn(1, 160)
        val small = androidx.compose.ui.graphics.ImageBitmap(w, h)
        val area = Size(w.toFloat(), h.toFloat())
        androidx.compose.ui.graphics.drawscope.CanvasDrawScope().draw(this, layoutDirection, androidx.compose.ui.graphics.Canvas(small), area) {
            drawRect(lerp(bg, a, .55f))
            fun light(col: Color, x: Float, y: Float, r: Float) =
                drawRect(Brush.radialGradient(listOf(col, col.copy(alpha = 0f)), Offset(x * w, y * h), r * maxOf(w, h)))
            light(a, .1f, .08f, .55f); light(b, .86f, .2f, .48f); light(c, .55f, .62f, .46f)
            drawRect(Brush.verticalGradient(.42f to bg.copy(alpha = 0f), .86f to bg))
        }
        onDrawBehind { drawImage(small, dstSize = androidx.compose.ui.unit.IntSize(size.width.roundToInt(), size.height.roundToInt()),
            filterQuality = androidx.compose.ui.graphics.FilterQuality.Low) }
    }
}

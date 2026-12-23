package local.orbit

import android.app.AlarmManager
import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.snapping.rememberSnapFlingBehavior
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Alarm
import androidx.compose.material.icons.rounded.BrightnessMedium
import androidx.compose.material.icons.rounded.ChatBubble
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.DesktopWindows
import androidx.compose.material.icons.rounded.Laptop
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material.icons.rounded.Timer
import androidx.compose.material.icons.rounded.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import androidx.core.content.edit
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.roundToInt

/** The laptop's own commands that fit on the deck: the ones that ask first (sleep, restart, shut down) stay off it,
 *  so a knock on the desk can't switch the laptop off. */
fun deckCommands(cmds: List<JSONObject>, max: Int = 7) = cmds.filter { !it.optBoolean("confirm") }.take(max)

/** What Desk mode remembers: which clock, its colours, what a tap opens, and whether it turns red in the dark. */
object DeskSetup {
    val AFTER = listOf("cards" to "Cards", "deck" to "Buttons", "shelf" to "Shelf")
    var face by mutableStateOf("block"); private set
    var ink by mutableIntStateOf(0); private set
    var after by mutableStateOf("cards"); private set
    var red by mutableStateOf(true); private set

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE)
    fun load(ctx: Context) = prefs(ctx).run {
        face = getString("desk_face", "block")!!.takeIf { f -> FACES.any { it.id == f } } ?: "block"
        ink = getInt("desk_ink", 0).coerceIn(INKS.indices)
        after = getString("desk_after", "cards")!!.takeIf { a -> AFTER.any { it.first == a } } ?: "cards"
        red = getBoolean("desk_red", true)
    }
    fun face(ctx: Context, v: String) { face = v; prefs(ctx).edit { putString("desk_face", v) } }
    fun ink(ctx: Context, v: Int) { ink = v; prefs(ctx).edit { putInt("desk_ink", v) } }
    fun after(ctx: Context, v: String) { after = v; prefs(ctx).edit { putString("desk_after", v) } }
    fun red(ctx: Context, v: Boolean) { red = v; prefs(ctx).edit { putBoolean("desk_red", v) } }
}

/** Dark enough for the red clock, given the light now (lux) and whether it is red already: a gap between, so it doesn't flicker. */
internal fun nightNow(lux: Float, was: Boolean) = if (was) lux < 8f else lux < 2f

/** Desk mode: the phone on its stand. Only a clock at first; swipe up or down for another, tap for the laptop's cards,
 *  buttons or a shelf (Settings), hold to change its looks. Works sideways and upright, and turns dim red in the dark. */
class DeskActivity : ComponentActivity(), SensorEventListener {
    private val night = mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Orbit.load(this)
        DeskSetup.load(this)
        zoomInAndOut()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR
        WindowCompat.setDecorFitsSystemWindows(window, false)
        window.attributes = window.attributes.apply { layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES }
        setContent { OrbitTheme { DeskScreen(night.value && DeskSetup.red) } }
    }

    override fun onWindowFocusChanged(has: Boolean) {  // (asked earlier, newer Androids forget it; and a dialog brings the bars back)
        super.onWindowFocusChanged(has)
        if (has) WindowInsetsControllerCompat(window, window.decorView).apply {
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            hide(WindowInsetsCompat.Type.systemBars())
        }
    }

    override fun onStart() {
        super.onStart()
        Watching.start(this)  // without it the screen underneath, stopping, unsubscribes and every card freezes
        Orbit.desk = true
        getSystemService(SensorManager::class.java).run { getDefaultSensor(Sensor.TYPE_LIGHT)?.let { registerListener(this@DeskActivity, it, SensorManager.SENSOR_DELAY_NORMAL) } }
    }

    override fun onStop() {
        super.onStop()
        Orbit.desk = false
        Watching.stop()
        getSystemService(SensorManager::class.java).unregisterListener(this)
    }

    override fun onSensorChanged(e: SensorEvent) {
        val dark = nightNow(e.values[0], night.value)
        if (dark == night.value) return
        night.value = dark
        window.attributes = window.attributes.apply { screenBrightness = if (dark && DeskSetup.red) .04f else WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE }
    }

    override fun onAccuracyChanged(s: Sensor?, a: Int) = Unit
}

private val OUT = CubicBezierEasing(.16f, 1f, .3f, 1f)
private val plain = @Composable { remember { MutableInteractionSource() } }

@Composable
private fun DeskScreen(night: Boolean) {
    val ctx = LocalContext.current
    val haptic = rememberHaptic()
    val scope = rememberCoroutineScope()
    var open by remember { mutableStateOf(false) }
    var edit by remember { mutableStateOf(false) }
    val at = FACES.indexOfFirst { it.id == DeskSetup.face }
    var dir by remember { mutableIntStateOf(1) }
    val ink = if (night) NIGHT else INKS[DeskSetup.ink]
    val back by animateColorAsState(ink.bg, tween(500), label = "back")
    var photo by remember { mutableStateOf<androidx.compose.ui.graphics.ImageBitmap?>(null) }
    LaunchedEffect(Unit) { photo = withContext(Dispatchers.IO) { DeskPhoto.load(ctx) } }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) scope.launch { photo = withContext(Dispatchers.IO) { DeskPhoto.save(ctx, uri) } ?: photo }
    }
    val sun = remember { zonePlace(ctx.resources.openRawResource(R.raw.zones).bufferedReader().readLines().asSequence(), java.util.TimeZone.getDefault().id)
        ?.let { sunTimes(java.time.ZonedDateTime.now(), it.first, it.second) } }
    fun turn(by: Int) { dir = by; haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); DeskSetup.face(ctx, FACES[(at + by).mod(FACES.size)].id) }
    BackHandler(open || edit) { open = false; edit = false }
    // an OLED screen shouldn't hold the same picture for hours: it creeps a few pixels a minute, too slow to see
    var minute by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) { while (true) { delay(60_000); minute++ } }
    val creep by animateFloatAsState(kotlin.math.sin(minute * .7f), tween(4000), label = "creep")
    val pull = remember { Animatable(0f) }
    val kind = FACES[at]
    LogLoad()
    BoxWithConstraints(Modifier.fillMaxSize().background(if (night) Color.Black else Color(0xFF060607))) {
        val tall = maxWidth < maxHeight
        val cut = WindowInsets.displayCutout.asPaddingValues()
        val side = LocalLayoutDirection.current.let { maxOf(cut.calculateLeftPadding(it), cut.calculateRightPadding(it)) }
        val l = if (tall) 0.dp else maxOf(side - 12.dp, 0.dp); val top = if (tall) maxOf(cut.calculateTopPadding() - 14.dp, 0.dp) else 0.dp
        val w = maxWidth; val h = maxHeight
        val after = DeskSetup.after
        // where the clock stands: everything, or its corner of what a tap opened
        val r: List<Dp> = when {
            edit -> if (tall) listOf(w * .13f, h * .08f, w * .74f, h * .50f) else listOf(w * .22f, h * .05f, w * .56f, h * .56f)
            !open || after == "shelf" -> listOf(0.dp, 0.dp, w, if (open) h * .515f else h)
            tall -> listOf(12.dp, top + 14.dp, w - 24.dp, if (after == "deck") h * .215f else h * .295f)
            after == "deck" -> listOf(l + 12.dp, 12.dp, 236.dp, (h - 24.dp) * .46f)
            else -> listOf(l + 12.dp, 12.dp, (w - l) * .464f, h - 24.dp)
        }
        val move = spring<Dp>(.83f, 210f)
        val x by animateDpAsState(r[0], move, label = "x"); val y by animateDpAsState(r[1], move, label = "y")
        val cw by animateDpAsState(r[2], move, label = "w"); val ch by animateDpAsState(r[3], move, label = "h")
        val round by animateDpAsState(if (edit || open && after != "shelf") 24.dp else 0.dp, spring(.83f, 210f), label = "round")
        val facts = DeskFacts(if (kind.id == "gauge") gauges() else emptyList(), photo, sun)

        Box(Modifier.fillMaxSize().pointerInput(Unit) {
            detectTapGestures(onLongPress = { haptic.performHapticFeedback(HapticFeedbackType.LongPress); open = false; edit = true }) {
                if (edit) edit = false else { open = !open; haptic.performHapticFeedback(if (open) HapticFeedbackType.GestureThresholdActivate else HapticFeedbackType.GestureEnd) }
            }
        }.pointerInput(at) {
            var far = 0f
            detectVerticalDragGestures(onDragStart = { far = 0f }, onDragCancel = { scope.launch { pull.animateTo(0f, spring(.6f, 420f)) } },
                onDragEnd = { if (abs(far) > 34.dp.toPx()) turn(if (far < 0) 1 else -1); scope.launch { pull.animateTo(0f, spring(.6f, 420f)) } }) { c, d ->
                c.consume(); far += d; scope.launch { pull.snapTo(far * .35f) }
            }
        }) {
            Box(Modifier.offset(x, y).size(cw.coerceAtLeast(1.dp), ch.coerceAtLeast(1.dp)).graphicsLayer {
                translationX = creep * 3.dp.toPx(); translationY = pull.value + creep * 2.dp.toPx(); clip = true; shape = RoundedCornerShape(round.coerceAtLeast(0.dp))  // the spring swings a little past square
            }.background(back)) {
                AnimatedContent(kind, transitionSpec = {
                    (slideInVertically(tween(620, easing = OUT)) { (it * .46f * dir).roundToInt() } + fadeIn(tween(420)) + scaleIn(tween(620, easing = OUT), 1.08f)) togetherWith
                        (slideOutVertically(tween(420, easing = OUT)) { (-it * .26f * dir).roundToInt() } + fadeOut(tween(300)) + scaleOut(tween(420, easing = OUT), .86f))
                }, contentKey = { it.id }, label = "clock") { DeskClock(it, ink, facts) }
            }
        }

        val dim by animateFloatAsState(if (night) .6f else 1f, tween(500), label = "dim")
        AnimatedVisibility(open && !edit, Modifier.graphicsLayer { alpha = dim }, enter = fadeIn(tween(1)), exit = fadeOut(tween(200)) + scaleOut(tween(200), .95f)) {
            Box(Modifier.fillMaxSize()) {
                when {
                    after == "shelf" -> Shelf(Modifier.align(Alignment.BottomStart).fillMaxWidth().height(if (tall) h * .40f else h * .47f), l)
                    after == "deck" && tall -> {
                        Row(Modifier.offset(12.dp, r[1] + r[3] + 12.dp).size(w - 24.dp, h * .19f), horizontalArrangement = Arrangement.spacedBy(10.dp)) { Knobs() }
                        KeyPages(3, 4, Modifier.offset(12.dp, r[1] + r[3] + 24.dp + h * .19f).size(w - 24.dp, h - (r[1] + r[3] + 24.dp + h * .19f) - 12.dp))
                    }
                    after == "deck" -> {
                        Row(Modifier.offset(l + 12.dp, r[3] + 24.dp).size(236.dp, h - r[3] - 36.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) { Knobs() }
                        KeyPages(5, 2, Modifier.offset(l + 260.dp, 12.dp).size(w - l - 272.dp, h - 20.dp))
                    }
                    tall -> Column(Modifier.offset(12.dp, r[1] + r[3] + 12.dp).size(w - 24.dp, h - r[1] - r[3] - 26.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Rise(0, false) { Stack(listOf("music", "chat", "next"), Modifier.weight(1f)) }
                        Rise(1, false) { Stack(listOf("battery", "system", "timer"), Modifier.weight(1f)) }
                        Rise(2, false) { KeyRow(Modifier.fillMaxWidth().height(82.dp)) }
                    }
                    else -> Column(Modifier.offset(r[0] + r[2] + 12.dp, 12.dp).size(w - r[0] - r[2] - 24.dp, h - 24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Rise(0, true) { Stack(listOf("music", "next", "chat"), Modifier.weight(1f)) }
                        Rise(1, true) { Stack(listOf("battery", "system", "timer"), Modifier.weight(1f)) }
                    }
                }
            }
        }

        AnimatedVisibility(edit, Modifier.align(Alignment.BottomCenter), enter = fadeIn(tween(250)) + slideInVertically(spring(.8f, 300f)) { it / 2 }, exit = fadeOut(tween(180)) + slideOutVertically(tween(220)) { it / 3 }) {
            Column(Modifier.fillMaxWidth().padding(bottom = if (tall) 30.dp else 14.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                val names = rememberScrollState()
                Row(Modifier.horizontalScroll(names).padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    FACES.forEachIndexed { i, f ->
                        val on = i == at
                        Chip(f.name, on) { dir = if (i > at) 1 else -1; haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); DeskSetup.face(ctx, f.id) }
                    }
                }
                Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (kind.id == "photo") Chip(if (photo == null) "Choose a photo" else "Another photo", true) { pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }
                    else if (kind.id != "sky") INKS.forEachIndexed { i, k ->
                        val on = i == DeskSetup.ink
                        val grow by animateFloatAsState(if (on) 1f else .82f, spring(.5f, 420f), label = "ink")
                        Box(Modifier.size(44.dp).graphicsLayer { scaleX = grow; scaleY = grow }.clip(CircleShape).border(2.dp, if (on) Color(0xFFECECEC) else Color(0xFF4A4D53), CircleShape).padding(5.dp).clip(CircleShape)
                            .background(Brush.linearGradient(0f to k.bg, .5f to k.bg, .5f to k.ac, 1f to k.ac))
                            .clickable(plain(), null, onClickLabel = k.name) { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); DeskSetup.ink(ctx, i) }
                            .semantics { selected = on; contentDescription = k.name })
                    }
                    if (!tall) { Spacer(Modifier.width(2.dp)); Layouts() }
                }
                if (tall) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { Layouts() }
            }
        }

        // the first few times, how it works
        val prefs = remember { ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE) }
        var tip by remember { mutableStateOf(prefs.getInt("desk_tips", 0) < 3 && !Demo.on) }
        LaunchedEffect(Unit) { if (tip) { prefs.edit { putInt("desk_tips", prefs.getInt("desk_tips", 0) + 1) }; delay(6000); tip = false } }
        AnimatedVisibility(tip && !open && !edit, Modifier.align(Alignment.TopCenter).padding(top = 22.dp), enter = fadeIn(), exit = fadeOut(tween(600))) {
            Text("Tap for more · swipe for another clock · hold to change its looks", Modifier.clip(CircleShape).background(Color(0xE6222428)).padding(horizontal = 16.dp, vertical = 9.dp),
                color = Color(0xFFECECEC), style = MaterialTheme.typography.labelMedium)
        }
    }
}

@Composable
private fun Layouts() {
    val ctx = LocalContext.current
    val haptic = rememberHaptic()
    for ((id, name) in DeskSetup.AFTER) Chip(name, id == DeskSetup.after) { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); DeskSetup.after(ctx, id) }
}

@Composable
private fun Chip(text: String, on: Boolean, tap: () -> Unit) {
    val bg by animateColorAsState(if (on) Color(0xFFECECEC) else Color(0xFF222428), label = "chip")
    Box(Modifier.height(40.dp).clip(RoundedCornerShape(12.dp)).background(bg).clickable(onClick = tap).semantics { selected = on }.padding(horizontal = 14.dp), contentAlignment = Alignment.Center) {
        Text(text, color = if (on) Color(0xFF111111) else Color(0xFFECECEC), style = MaterialTheme.typography.labelLarge, maxLines = 1)
    }
}

/** Comes in from the side (or from below) one after another. */
@Composable
private fun ColumnScope.Rise(i: Int, sideways: Boolean, content: @Composable ColumnScope.() -> Unit) {
    val p = remember { Animatable(0f) }
    LaunchedEffect(Unit) { delay(60L + i * 70); p.animateTo(1f, spring(.78f, 230f)) }
    Column(Modifier.then(if (i < 2) Modifier.weight(1f) else Modifier).graphicsLayer {
        val q = 1 - p.value
        if (sideways) translationX = q * 90.dp.toPx() else translationY = q * 60.dp.toPx()
        alpha = p.value.coerceIn(0f, 1f); scaleX = 1 - .1f * q; scaleY = 1 - .1f * q
    }, content = content)
}

/** The computer's status while it is connected: a lost computer's last song and numbers aren't shown as now's. */
@Composable
private fun live(): JSONObject? {
    val st by OrbitLink.stats.collectAsState()
    val link by OrbitLink.state.collectAsState()
    return st.takeIf { link == LinkState.Online }
}

/** The gauges on the Cockpit clock: the laptop's, or this phone's battery while it's away. */
@Composable
private fun gauges(): List<Triple<String, Float?, String>> {
    val st = live()
    val top = rememberTop(5000).takeIf { st != null }
    val ctx = LocalContext.current
    val mine = remember(st) { ctx.getSystemService(android.os.BatteryManager::class.java).getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY).toFloat() }
    return listOf(Triple(if (st?.optJSONObject("battery") == null) "Phone" else "Battery", st?.optJSONObject("battery")?.optInt("pct")?.toFloat() ?: mine, "%"),
        Triple("CPU", st?.optInt("cpu")?.toFloat(), "%"), Triple("RAM", st?.optJSONObject("mem")?.optInt("pct")?.toFloat(), "%"),
        Triple("Heat", top?.optJSONObject("temp")?.optInt("cpu")?.takeIf { it > 0 }?.toFloat(), "°"))
}

// ---------------------------------------------------------------- the cards

/** Cards on top of each other: flick up or down for the next. The one leaving sinks back, the new one slides over it. */
@Composable
private fun Stack(ids: List<String>, modifier: Modifier = Modifier) {
    val pager = rememberPagerState { ids.size }
    val haptic = rememberHaptic()
    LaunchedEffect(pager) { var first = true; snapshotFlow { pager.currentPage }.collect { if (!first) haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); first = false } }
    Box(modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp))) {
        VerticalPager(pager, Modifier.fillMaxSize()) { i ->
            Box(Modifier.fillMaxSize().zIndex(i.toFloat()).graphicsLayer {
                val d = pager.currentPage - i + pager.currentPageOffsetFraction  // above 0: on its way out, upwards
                if (d > 0) { translationY = d * size.height * .74f; val s = 1 - minOf(1f, d) * .10f; scaleX = s; scaleY = s; alpha = (1 - d * 1.2f).coerceIn(0f, 1f) }
            }) { Widget(ids[i]) }
        }
        Column(Modifier.align(Alignment.CenterEnd).padding(end = 7.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            repeat(ids.size) { i ->
                val on by animateFloatAsState(if (pager.currentPage == i) 1f else 0f, spring(.7f, 400f), label = "dot")
                Box(Modifier.size(5.dp, 5.dp + 11.dp * on).clip(CircleShape).background(Color.White.copy(alpha = .3f + .7f * on)))
            }
        }
    }
}

@Composable
private fun Shelf(modifier: Modifier, left: Dp) {
    val list = rememberLazyListState()
    val ids = listOf("music", "battery", "timer", "next", "system", "chat")
    LazyRow(modifier, list, PaddingValues(start = left + 16.dp, end = 16.dp, bottom = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), flingBehavior = rememberSnapFlingBehavior(list)) {
        items(ids.size) { i ->
            val p = remember { Animatable(if (i < 3) 0f else 1f) }
            LaunchedEffect(Unit) { delay(60L + i * 70); p.animateTo(1f, spring(.78f, 230f)) }
            Box(Modifier.width(318.dp).fillMaxHeight().graphicsLayer { translationY = (1 - p.value) * 60.dp.toPx(); alpha = p.value.coerceIn(0f, 1f) }.clip(RoundedCornerShape(24.dp))) { Widget(ids[i]) }
        }
    }
}

@Composable
private fun Head(icon: ImageVector, text: String, end: String = "") = Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
    Icon(icon, null, tint = Orbit.Dim, modifier = Modifier.size(16.dp))
    Text(text, Modifier.padding(start = 7.dp).weight(1f), color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, maxLines = 1)
    if (end.isNotEmpty()) Text(end, color = Orbit.Text, style = MaterialTheme.typography.labelMedium, maxLines = 1)
}

@Composable
private fun Widget(id: String) {
    val st = live()
    val media = st?.optJSONObject("media")
    val base = Modifier.fillMaxSize().background(Orbit.Surface)
    val pad = PaddingValues(start = 17.dp, top = 14.dp, end = 22.dp, bottom = 14.dp)
    when (id) {
        "music" -> Box(base.wash(rememberWash(rememberArt(media))).padding(pad)) { if (st == null) Away() else MusicPanel(media) }
        "battery" -> Column(base.padding(pad), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val bat = st?.optJSONObject("battery")
            val power = rememberPower()
            Head(if (isPc(st)) Icons.Rounded.DesktopWindows else Icons.Rounded.Laptop, if (bat == null) "This computer" else "Laptop battery", if (bat != null) power.words(bat) else "")
            if (st == null) Away() else if (bat == null) power.info?.let { i ->
                Row(Modifier.weight(1f), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    Column {
                        val (n, unit) = upFor(i.optLong("uptime"))
                        Row(verticalAlignment = Alignment.Bottom) {
                            Text(n, fontFamily = Orbit.Mono, fontSize = 38.sp, lineHeight = 40.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-2).sp)
                            Text(unit, Modifier.padding(start = 5.dp, bottom = 5.dp), color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                        }
                        i.optJSONObject("disk")?.let { Text("${human(it.optLong("free"))} free", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium) }
                    }
                    i.optJSONArray("hours")?.takeIf { it.length() > 0 }?.let { HourBars(it, Modifier.weight(1f).fillMaxHeight(), "How busy the computer was, the last 24 hours", 0) }
                }
            } else Row(Modifier.weight(1f), verticalAlignment = Alignment.Bottom) {
                Text("${bat.optInt("pct")}", fontFamily = Orbit.Mono, fontSize = 48.sp, lineHeight = 48.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-3).sp)
                Text("%", Modifier.padding(start = 4.dp, bottom = 5.dp, end = 18.dp), color = Orbit.Dim, style = MaterialTheme.typography.titleSmall)
                power.info?.optJSONArray("hours")?.takeIf { it.length() > 0 }?.let { HourBars(it, Modifier.weight(1f).fillMaxHeight()) }
            }
            PowerSwitch(power)
        }
        "system" -> Column(base.padding(top = 14.dp)) {
            val top = rememberTop()
            Column(Modifier.padding(start = 17.dp, end = 22.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Head(Icons.Rounded.Memory, "System", top?.optJSONObject("temp")?.optInt("cpu")?.takeIf { it > 0 }?.let { "$it °C" }.orEmpty())
                if (st == null) Away() else if (top == null) Text("Asking the computer…", color = Orbit.Dim, style = MaterialTheme.typography.bodyMedium) else Row {
                    BigNumber(load.lastOrNull()?.first?.roundToInt() ?: 0, "CPU", Orbit.Indigo, Modifier.weight(1f))
                    BigNumber(load.lastOrNull()?.second?.roundToInt() ?: 0, "RAM", Orbit.Text, Modifier.weight(1f))
                }
            }
            if (st != null && top != null) LoadChart(Modifier.fillMaxWidth().weight(1f).padding(top = 4.dp))
        }
        "next" -> Column(base.padding(pad)) { Next() }
        "chat" -> Column(base.padding(pad)) { Chat() }
        "timer" -> Box(base.padding(pad)) { Focus() }
    }
}

@Composable
private fun Away() = Text("The computer isn't connected.", color = Orbit.Dim, style = MaterialTheme.typography.bodyMedium)

/** What's coming: the phone's next alarm (Android tells it without a permission) and notes with a reminder. */
@Composable
private fun Next() {
    val ctx = LocalContext.current
    val notes by OrbitLink.notes.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(30_000); now = System.currentTimeMillis() } }
    Head(Icons.Rounded.Alarm, "Next up")
    val time = SimpleDateFormat(if (android.text.format.DateFormat.is24HourFormat(ctx)) "EEE HH:mm" else "EEE h:mm a", Locale.getDefault())
    val list = (listOfNotNull(ctx.getSystemService(AlarmManager::class.java)?.nextAlarmClock?.triggerTime?.let { Triple(it, "Alarm", "on this phone") }) +
        notes.filter { it.optLong("remind") * 1000 > now && !it.optBoolean("done") }.map { Triple(it.optLong("remind") * 1000, it.optString("title").ifEmpty { it.optString("text") }, "from your notes") })
        .sortedBy { it.first }.take(3)
    if (list.isEmpty()) Text("Nothing planned. Alarms on this phone and notes with a reminder show up here.", Modifier.padding(top = 10.dp), color = Orbit.Dim, style = MaterialTheme.typography.bodyMedium)
    Column(Modifier.fillMaxHeight(), verticalArrangement = Arrangement.SpaceEvenly) {
        list.forEachIndexed { i, (at, what, from) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(10.dp).clip(CircleShape).background(if (i == 0) Orbit.Indigo else Orbit.Line))
                Column(Modifier.padding(start = 12.dp)) {
                    Text(what, style = if (i == 0) MaterialTheme.typography.titleMedium else MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text("${time.format(Date(at))} · $from", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium, maxLines = 1)
                }
            }
        }
    }
}

/** The newest message that can be answered, with a few quick answers. */
@Composable
private fun Chat() {
    val haptic = rememberHaptic()
    var msg by remember { mutableStateOf<JSONObject?>(null) }
    var gone by rememberSaveable { mutableStateOf("") }  // kept while the card is swiped away
    var on by remember { mutableStateOf(true) }
    LaunchedEffect(Unit) {
        while (true) {
            on = Demo.on || PhoneSide.listenerEnabled()
            val a = if (Demo.on) Demo.messages else PhoneSide.notifList()
            msg = (0 until a.length()).map { a.getJSONObject(it) }.lastOrNull { it.optBoolean("reply") && it.optString("key") != gone }
            delay(3000)
        }
    }
    val m = msg
    Head(Icons.Rounded.ChatBubble, "Messages", m?.optString("app").orEmpty())
    if (!on) return Text("Turn on notification access in Orbit Link's settings and messages show here.", Modifier.padding(top = 10.dp), color = Orbit.Dim, style = MaterialTheme.typography.bodyMedium)
    if (m == null) return Text("No messages waiting.", Modifier.padding(top = 10.dp), color = Orbit.Dim, style = MaterialTheme.typography.bodyMedium)
    fun end() { haptic.performHapticFeedback(HapticFeedbackType.Confirm); gone = m.optString("key"); msg = null }
    Column(Modifier.fillMaxHeight(), verticalArrangement = Arrangement.SpaceBetween) {
        Column(Modifier.padding(top = 8.dp)) {
            Text(m.optString("title"), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(m.optString("text"), color = Orbit.Text.copy(alpha = .8f), style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
            for (a in listOf("OK", "On my way", "I'll call you")) Quick(a) { if (!Demo.on && !PhoneSide.reply(m.optString("key"), a)) OrbitLink.toast.value = "That app didn't take the reply"; end() }
            Quick("", Icons.Rounded.Check, "Clear it") { if (!Demo.on) PhoneSide.dismiss(m.optString("key")); end() }
        }
    }
}

@Composable
private fun Quick(text: String, icon: ImageVector? = null, label: String = text, tap: () -> Unit) =
    Row(Modifier.height(40.dp).clip(RoundedCornerShape(13.dp)).background(Orbit.Text.copy(alpha = .10f)).clickable(onClickLabel = label, onClick = tap).padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        if (icon != null) Icon(icon, label, modifier = Modifier.size(18.dp)) else Text(text, style = MaterialTheme.typography.labelLarge, maxLines = 1)
    }

/** The phone's own timer (the same one the laptop can set): pick the minutes, start, watch the ring empty. */
@Composable
private fun Focus() {
    val ctx = LocalContext.current
    val haptic = rememberHaptic()
    var minutes by rememberSaveable { mutableIntStateOf(25) }
    var end by remember { mutableStateOf(Clock.runningTimer(ctx)) }
    // the ring's full turn: taken again for each timer, so one the computer sets while the card shows empties too
    val whole = remember(end?.first) { maxOf(1L, (end?.first ?: 0L) - System.currentTimeMillis()) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { now = System.currentTimeMillis(); if (!Demo.on) end = Clock.runningTimer(ctx); delay(1000 - now % 1000) } }
    val left = end?.let { ((it.first - now) / 1000.0).coerceAtLeast(0.0) }
    val part by animateFloatAsState(if (left == null) 1f else (left * 1000 / whole).toFloat().coerceIn(0f, 1f), tween(1000, easing = LinearEasing), label = "ring")
    fun start() {
        haptic.performHapticFeedback(HapticFeedbackType.Confirm)
        if (Demo.on) { end = System.currentTimeMillis() + minutes * 60_000L to "Focus"; return }
        Clock.init(ctx)
        val r = Clock.timer(minutes * 60, "Focus")
        if (r.optBoolean("ok")) end = Clock.runningTimer(ctx) else OrbitLink.toast.value = r.optString("msg")
    }
    Row(Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
        val (acc, line) = Orbit.Indigo to Orbit.Line
        Canvas(Modifier.fillMaxHeight(.86f).width(96.dp)) {
            val d = minOf(size.width, size.height) * .88f; val o = Offset((size.width - d) / 2, (size.height - d) / 2); val s = androidx.compose.ui.geometry.Size(d, d); val st = Stroke(d * .08f, cap = StrokeCap.Round)
            drawArc(line, 0f, 360f, false, o, s, style = st); drawArc(acc, -90f, 360f * part, false, o, s, style = st)
        }
        Column(Modifier.weight(1f).padding(start = 18.dp)) {
            val s = (left ?: minutes * 60.0).toInt()
            Text(if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%02d:%02d".format(s / 60, s % 60), fontFamily = Orbit.Mono, fontSize = 34.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-2).sp, maxLines = 1)
            if (left != null) Text(end!!.second.ifEmpty { "Timer" }, color = Orbit.Dim, style = MaterialTheme.typography.labelLarge, maxLines = 1)
            else Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for ((by, icon) in listOf(-5 to Icons.Rounded.Remove, 5 to Icons.Rounded.Add)) Box(Modifier.size(40.dp).clip(CircleShape).background(Orbit.Text.copy(alpha = .10f))
                    .clickable(onClickLabel = if (by < 0) "Five minutes less" else "Five minutes more") { haptic.performHapticFeedback(HapticFeedbackType.SegmentTick); minutes = (minutes + by).coerceIn(5, 180) },
                    contentAlignment = Alignment.Center) { Icon(icon, if (by < 0) "Five minutes less" else "Five minutes more", modifier = Modifier.size(20.dp)) }
            }
        }
        Box(Modifier.size(52.dp).clip(CircleShape).background(if (left == null) Orbit.Text else Orbit.Text.copy(alpha = .14f)).clickable {
            if (left == null) start() else { haptic.performHapticFeedback(HapticFeedbackType.Reject); if (!Demo.on) Clock.stop(Clock.TIMER, true); end = null }
        }, contentAlignment = Alignment.Center) {
            Icon(if (left == null) Icons.Rounded.PlayArrow else Icons.Rounded.Stop, if (left == null) "Start the timer" else "Stop the timer", tint = if (left == null) Orbit.Navy else Orbit.Text, modifier = Modifier.size(26.dp))
        }
    }
}

// ---------------------------------------------------------------- the button deck

@Composable
private fun androidx.compose.foundation.layout.RowScope.Knobs() {
    val st = live()
    val vol = st?.optJSONObject("volume")
    Knob("Volume", Icons.Rounded.VolumeUp, vol?.takeIf { !it.isNull("pct") }?.optInt("pct"), Modifier.weight(1f), ::setVolume)
    Knob("Brightness", Icons.Rounded.BrightnessMedium, st?.takeIf { !it.isNull("brightness") }?.optInt("brightness"), Modifier.weight(1f), ::setBrightness)
}

/** How far (percent) a finger going round a knob turned it: the short way, over 270 degrees. */
internal fun knobTurn(from: Float, to: Float): Float {
    var d = to - from
    if (d > PI) d -= (2 * PI).toFloat()
    if (d < -PI) d += (2 * PI).toFloat()
    return d * 57.2958f / 2.7f
}

@Composable
private fun Knob(label: String, icon: ImageVector, value: Int?, modifier: Modifier, change: (Int) -> Unit) {
    val haptic = rememberHaptic()
    var held by remember { mutableStateOf(false) }
    var v by remember { mutableFloatStateOf(value?.toFloat() ?: 0f) }
    if (!held && value != null) v = value.toFloat()
    var sent by remember { mutableIntStateOf(-1) }
    val say by rememberUpdatedState(change)
    fun set(x: Float, final: Boolean = false) {
        val was = (v / 3.33f).roundToInt(); v = x.coerceIn(0f, 100f); val step = (v / 3.33f).roundToInt()
        if (step != was) haptic.performHapticFeedback(if (v <= 0f || v >= 100f) HapticFeedbackType.GestureThresholdActivate else HapticFeedbackType.SegmentFrequentTick)
        val i = v.roundToInt(); if (final || abs(i - sent) >= 2) { sent = i; say(i) }
    }
    val shown by animateFloatAsState(v, if (held) spring(1f, 3000f) else spring(.6f, 300f), label = "knob")
    val grow by animateFloatAsState(if (held) 1.07f else 1f, spring(.45f, 520f), label = "held")
    val p = remember { Animatable(0f) }
    LaunchedEffect(Unit) { delay(40); p.animateTo(1f, spring(.7f, 230f)) }
    Box(modifier.fillMaxHeight().graphicsLayer { alpha = p.value.coerceIn(0f, 1f); translationY = (1 - p.value) * 60.dp.toPx() }.clip(RoundedCornerShape(24.dp)).background(Orbit.Surface)
        .semantics(mergeDescendants = true) { contentDescription = label; progressBarRangeInfo = ProgressBarRangeInfo(v, 0f..100f); setProgress { set(it, true); true } }
        .pointerInput(value == null) {
            if (value == null) return@pointerInput
            awaitEachGesture {
                val down = awaitFirstDown(); down.consume(); held = true
                val c = Offset(size.width / 2f, size.height * .42f)
                fun ang(o: Offset) = atan2(o.y - c.y, o.x - c.x)
                var a = ang(down.position)
                while (true) {
                    val e = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
                    if (!e.pressed) break
                    if (e.positionChange() != Offset.Zero) { val n = ang(e.position); set(v + knobTurn(a, n)); a = n; e.consume() }
                }
                set(v, true); held = false
            }
        }) {
        val (acc, off, ink) = Triple(Orbit.Indigo, Color(0xFF44474E), Orbit.Text)
        Canvas(Modifier.fillMaxSize()) {
            val c = Offset(size.width / 2, size.height * .42f); val r = minOf(size.width * .44f, size.height * .36f)
            for (i in 0..30) {
                val a = Math.toRadians(-135.0 + i * 9).toFloat(); val on = value != null && i / 30f * 100 <= shown + .5f
                fun at(d: Float) = Offset(c.x + d * kotlin.math.sin(a), c.y - d * kotlin.math.cos(a))
                drawLine(if (on) acc else off, at(r), at(r * .88f), 2.4.dp.toPx(), StrokeCap.Round)
            }
            val k = r * .69f * grow
            drawCircle(Color.Black, k * 1.02f, c + Offset(0f, k * .16f), .45f)
            drawCircle(Brush.linearGradient(listOf(Color(0xFF4A4E56), Color(0xFF2A2D32)), c - Offset(k * .4f, k), c + Offset(k * .4f, k)), k, c)
            val a = Math.toRadians(-135.0 + shown * 2.7).toFloat()
            fun at(d: Float) = Offset(c.x + d * kotlin.math.sin(a), c.y - d * kotlin.math.cos(a))
            drawLine(if (value == null) off else ink, at(k * .82f), at(k * .40f), 4.dp.toPx(), StrokeCap.Round)
        }
        Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(horizontal = 18.dp, vertical = 13.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text(if (value == null) "–" else "${shown.roundToInt().coerceIn(0, 100)}", fontFamily = Orbit.Mono, style = MaterialTheme.typography.titleMedium)
            Icon(icon, null, tint = Orbit.Dim, modifier = Modifier.size(19.dp))
        }
    }
}

/** The deck's buttons in order: three live ones, the ones the laptop always has, then the user's own commands. */
@Composable
private fun deckKeys(): List<Pair<String, Shortcut?>> {
    val ctx = LocalContext.current
    val cmds by OrbitLink.commands.collectAsState()
    val st by OrbitLink.stats.collectAsState()
    val by = shortcuts(st ?: JSONObject(), {}, { ctx.startActivity(Intent(ctx, ScreenActivity::class.java)) }) { _, _, _ -> }.associateBy { it.id }
    val safe = deckCommands(cmds, 40).map { it.optString("id") }
    val first = listOf("lock", "screenshot", "mic", "caffeine", "view", "board", "pen", "mute", "send", "hotspot")
    return listOf("music" to null, "cpu" to null, "power" to null) + (first + safe.filter { it !in first }).mapNotNull { id -> by[id]?.takeIf { id == "lock" || id != "sleep" }?.let { id to it } }
}

@Composable
private fun KeyPages(cols: Int, rows: Int, modifier: Modifier) {
    val pages = deckKeys().chunked(cols * rows)
    val pager = rememberPagerState { pages.size }
    Column(modifier) {
        HorizontalPager(pager, Modifier.weight(1f).clip(RoundedCornerShape(20.dp)), pageSpacing = 10.dp) { p ->
            Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                for (y in 0 until rows) Row(Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    for (x in 0 until cols) {
                        val k = pages.getOrNull(p)?.getOrNull(y * cols + x)
                        if (k == null) Spacer(Modifier.weight(1f)) else Key(k.first, k.second, if (p == 0) y * cols + x else -1, Modifier.weight(1f).fillMaxHeight())
                    }
                }
            }
        }
        Row(Modifier.align(Alignment.CenterHorizontally).padding(top = 8.dp).height(6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            if (pages.size > 1) repeat(pages.size) { i -> Box(Modifier.size(if (pager.currentPage == i) 18.dp else 6.dp, 6.dp).clip(CircleShape).background(if (pager.currentPage == i) Orbit.Text else Orbit.Line)) }
        }
    }
}

@Composable
private fun KeyRow(modifier: Modifier) {
    val by = deckKeys().toMap()
    Row(modifier, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (id in listOf("power", "mic", "caffeine", "lock")) Key(id, by[id], -1, Modifier.weight(1f).fillMaxHeight(), small = true)
    }
}

@Composable
private fun Key(id: String, sc: Shortcut?, i: Int, modifier: Modifier, small: Boolean = false) {
    val haptic = rememberHaptic()
    val p = remember { Animatable(if (i < 0) 1f else 0f) }
    LaunchedEffect(Unit) { if (i >= 0) { delay(60L + i * 22); p.animateTo(1f, spring(.72f, 260f)) } }
    val touch = remember { MutableInteractionSource() }
    val down by touch.collectIsPressedAsState()
    val press by animateFloatAsState(if (down) .92f else 1f, spring(.45f, 600f), label = "press")
    val flash = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val st = live()
    val power = if (id == "power") rememberPower() else null
    val on = sc?.on == true || power?.mode == "performance"
    val green = power?.mode == "power-saver"
    val bg by animateColorAsState(if (on) Orbit.Indigo else if (green) Color(0xFF24382B) else Orbit.Surface, label = "key")
    val fg = if (on) Orbit.OnAccent else if (green) Color(0xFF8FE0AA) else Orbit.Text
    val media = st?.optJSONObject("media")
    val name = when (id) { "music" -> "Play or pause"; "cpu" -> "Processor"; "power" -> "Power mode"; else -> sc?.name ?: id }
    Box(modifier.graphicsLayer { val s = press * (.86f + .14f * p.value); scaleX = s; scaleY = s; alpha = p.value.coerceIn(0f, 1f); translationY = (1 - p.value) * 60.dp.toPx() }
        .clip(RoundedCornerShape(if (small) 20.dp else 22.dp)).background(bg).background(Orbit.Indigo.copy(alpha = flash.value))
        .clickable(touch, null, onClickLabel = name) {
            haptic.performHapticFeedback(if (sc != null) HapticFeedbackType.VirtualKey else HapticFeedbackType.Confirm)
            when (id) {
                "music" -> mediaDo(media?.optString("player").orEmpty(), "PlayPause")
                "power" -> power?.modes?.takeIf { it.isNotEmpty() }?.let { m -> power.set(m[(m.indexOf(power.mode) + 1) % m.size]) }
                "cpu" -> Unit
                else -> { sc?.act?.invoke(); if (sc?.on != true) scope.launch { flash.snapTo(.9f); flash.animateTo(0f, tween(420)) } }
            }
        }.semantics { if (on) selected = true }) {
        when (id) {
            "music" -> MusicKey(media)
            "cpu" -> {
                rememberTop(4000)
                LoadChart(Modifier.align(Alignment.BottomCenter).fillMaxWidth().fillMaxHeight(.6f))
                Column(Modifier.padding(14.dp)) {
                    Text("${load.lastOrNull()?.first?.roundToInt() ?: "–"}%", fontFamily = Orbit.Mono, fontSize = 25.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-1.2).sp)
                    Text("CPU", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                }
            }
            else -> Column(Modifier.align(Alignment.Center).padding(horizontal = 6.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(if (small) 6.dp else 10.dp)) {
                val face = if (power != null) POWER[power.mode] ?: POWER.getValue("balanced") else (sc?.icon ?: Icons.Rounded.Timer) to name
                AnimatedContent(face, transitionSpec = { (scaleIn(spring(.5f, 420f), .6f) + fadeIn()) togetherWith (scaleOut(tween(120), .6f) + fadeOut(tween(120))) }, label = "icon") {
                    Icon(it.first, null, tint = fg, modifier = Modifier.size(if (small) 24.dp else 32.dp))
                }
                Text(face.second, color = if (on) fg else Orbit.Text.copy(alpha = .75f), style = if (small) MaterialTheme.typography.labelSmall else MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

@Composable
private fun BoxScope.MusicKey(m: JSONObject?) {
    val art = rememberArt(m)
    val title = m?.optString("title").orEmpty()
    val playing = m?.optString("status") == "Playing"
    if (art != null) Image(art.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = if (art == null) 0f else if (playing) .15f else .45f)))
    if (playing) {
        val beat by rememberInfiniteTransition(label = "eq").animateFloat(0f, (2 * PI).toFloat(), infiniteRepeatable(tween(1600, easing = LinearEasing)), label = "beat")
        Canvas(Modifier.align(Alignment.BottomStart).padding(14.dp).size(26.dp, 20.dp)) {
            for (i in 0..2) { val h = size.height * (.35f + .6f * abs(kotlin.math.sin(beat * (i + 1) + i))); drawRoundRect(Color.White, Offset(i * size.width / 3, size.height - h), androidx.compose.ui.geometry.Size(size.width / 5, h), androidx.compose.ui.geometry.CornerRadius(3f)) }
        }
    } else Icon(if (m == null) Icons.Rounded.MusicNote else Icons.Rounded.PlayArrow, null, Modifier.align(Alignment.Center).size(34.dp), tint = if (art == null) Orbit.Text else Color.White)
    if (playing && art == null) Icon(Icons.Rounded.Pause, null, Modifier.align(Alignment.Center).size(34.dp), tint = Orbit.Text)
    if (art == null && title.isNotEmpty()) Text(title, Modifier.align(Alignment.TopStart).padding(12.dp), color = Orbit.Text.copy(alpha = .75f),
        style = MaterialTheme.typography.labelMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
}

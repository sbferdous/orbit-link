package local.orbit

import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.ActivityInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Matrix
import android.graphics.Paint
import android.os.Bundle
import android.text.InputType
import android.view.GestureDetector
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import kotlin.math.roundToInt
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.DoNotTouch
import androidx.compose.material.icons.rounded.OpenWith
import androidx.compose.material.icons.rounded.SportsEsports
import androidx.compose.material.icons.rounded.TouchApp
import androidx.compose.material.icons.rounded.Keyboard
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.TextFields
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import org.json.JSONObject
import kotlin.concurrent.thread
import kotlin.math.abs

/**
 * The phone as the laptop's second screen, drawn by Orbit itself (no VNC app needed).
 * With the extra "view": the laptop's own screen instead, lid open or closed; it stops when this closes.
 * With the extra "app" (a .desktop id): that laptop app alone, on a screen of its own made at this phone's exact
 * size and density, so it looks and feels like a phone app; closing this sends it back to the laptop's screen.
 */
class ScreenActivity : ComponentActivity() {
    private val viewing by lazy { intent.getBooleanExtra("view", false) }
    private val appId by lazy { intent.getStringExtra("app") }
    private val inApp get() = appId != null
    private var launched = false  // the app is open: "Try again" only reconnects, it doesn't open another
    private val key by lazy { if (inApp) "app_" else "" }  // apps keep their own joystick/touch choice
    private lateinit var fb: FbView
    @Volatile private var rfb: Rfb? = null
    private var status by mutableStateOf("Connecting…")
    private var ctrl by mutableStateOf(false)
    private var alt by mutableStateOf(false)
    private var layout = JSONObject()
    private val prefs by lazy { getSharedPreferences("orbit", MODE_PRIVATE) }
    private var pad by mutableStateOf(true)  // joystick and mouse buttons on screen
    private var touch by mutableStateOf(false)  // touches are the mouse (else they zoom and look around)
    private var adjusting by mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Orbit.load(this)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) // a monitor doesn't fall asleep
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        fb = FbView(this)
        pad = prefs.getBoolean("${key}screen_pad", !inApp)  // an app is used like a phone app: touch, no joystick
        touch = prefs.getBoolean("${key}screen_touch", !pad)
        fb.touchInput = touch
        val root = FrameLayout(this)
        val d = resources.displayMetrics.density
        // an app gets the space between the tool bar and the key row, so nothing covers it
        root.addView(fb, FrameLayout.LayoutParams(-1, -1).apply { if (inApp) { topMargin = (54 * d).toInt(); bottomMargin = (46 * d).toInt() } })
        root.addView(ComposeView(this).apply { setContent { Overlay() } })
        setContentView(root)
        OrbitLink.init(this)
        OrbitLink.connect()  // brought back by Android on its own: what's asked below waits for the link
        if (inApp) {
            requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LOCKED  // the app's screen was made this way up
            status = "Opening ${intent.getStringExtra("title") ?: "the app"}…"
            fb.post { start() }  // after layout: the app's screen is made exactly the size of this view
        } else start()
    }

    private fun start() {
        if (!inApp) status = "Connecting…"
        val ask = JSONObject().put("t", "screen").put("do", if (inApp && !launched) "app" else if (viewing) "view" else "status")
        if (inApp && !launched) ask.put("app", appId).put("size", "${fb.width}x${fb.height}").put("scale", resources.displayMetrics.density)
        OrbitLink.request(ask) { r ->
            layout = r.optJSONObject("layout") ?: JSONObject()
            if (!inApp) runOnUiThread {
                requestedOrientation = if (!viewing && layout.optBoolean("portrait")) ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
                else ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            }
            if (inApp && !r.optBoolean("app")) {
                status = r.optString("error").ifEmpty { if (launched) "The app's screen was closed" else "Couldn't open the app" }
                return@request
            }
            launched = inApp
            if (viewing && !r.optBoolean("viewing")) {
                status = r.optString("error").ifEmpty { "Couldn't show the computer's screen" }; return@request
            }
            if (!viewing && !inApp && !r.optBoolean("on")) { status = "The second screen is off. Turn it on from Home."; return@request }
            val tls = OrbitLink.pinnedTls() ?: run { status = "Pair with the computer first"; return@request }
            thread(name = "rfb") {
                val c = Rfb(OrbitLink.host(), r.optInt("port", 47393), r.optString("user"), r.optString("password"), tls)
                try {
                    c.connect()
                } catch (e: Exception) {
                    status = if (e is java.net.SocketException || e is java.net.SocketTimeoutException) "Couldn't reach the computer's screen. Are both on the same Wi-Fi? On a Windows PC: Orbit Link → Settings → Setup guide checks what's in the way"
                    else e.message ?: "Couldn't reach the computer's screen"
                    return@thread
                }
                if (isDestroyed) { c.close(); return@thread }  // closed while connecting: don't leave it running
                rfb = c
                fb.attach(c)
                status = ""
                c.run(object : Rfb.Listener {
                    override fun resized(w: Int, h: Int) = fb.resize(w, h)
                    override fun updated(x: Int, y: Int, w: Int, h: Int) = fb.blit(x, y, w, h)
                    override fun done() { if (!isFinishing) status = "Disconnected" }
                })
            }
        }
    }

    override fun onStart() { super.onStart(); Watching.start(this) }  // or the link drops under this page
    override fun onStop() { Watching.stop(); super.onStop() }

    override fun onDestroy() {
        rfb?.close()
        if ((viewing || inApp) && isFinishing) OrbitLink.request(JSONObject().put("t", "screen").put("on", false)) {}  // stop sharing
        super.onDestroy()
    }

    /** A key from the row or the keyboard, with Ctrl/Alt held if they're latched (then they let go). */
    fun type(sym: Int) {
        val c = rfb ?: return
        thread {
            if (ctrl) c.key(Rfb.CTRL, true)
            if (alt) c.key(Rfb.ALT, true)
            c.tap(sym)
            if (alt) c.key(Rfb.ALT, false)
            if (ctrl) c.key(Rfb.CTRL, false)
        }
        ctrl = false; alt = false
    }

    private fun screenDo(m: JSONObject) = OrbitLink.request(m.put("t", "screen")) { r ->
        if (!r.optBoolean("ok")) OrbitLink.toast.value = r.optString("error").ifEmpty { "The computer couldn't do that" }
    }

    private fun showPad(on: Boolean) {
        pad = on
        if (on) useTouch(false)  // the joystick drives; fingers zoom and look around
        prefs.edit().putBoolean("${key}screen_pad", on).apply()
    }

    private fun useTouch(on: Boolean) {
        touch = on
        fb.touchInput = on
        prefs.edit().putBoolean("${key}screen_touch", on).apply()
    }

    @Composable
    private fun Overlay() {
        Box(Modifier.fillMaxSize()) {
            if (pad) PadControls()
            if (status.isNotEmpty()) Column(Modifier.align(Alignment.Center).clip(RoundedCornerShape(14.dp))
                .background(Color(0xEE1A1B1E)).padding(18.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(status, color = Color(0xFFECECEC))
                if (status == "Disconnected" || !status.endsWith("…")) Text("Try again", color = Color(0xFFFF7A45),
                    fontWeight = FontWeight.W600, modifier = Modifier.padding(top = 10.dp).clickable { start() })
            }
            Row(Modifier.align(Alignment.TopEnd).padding(top = 10.dp, end = 12.dp).clip(RoundedCornerShape(11.dp))
                .background(Color(0xE61A1B1E)).padding(4.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                Tool(Icons.Rounded.SportsEsports, if (pad) "Hide the joystick" else "Show the joystick", pad) { showPad(!pad) }
                Tool(if (touch) Icons.Rounded.TouchApp else Icons.Rounded.DoNotTouch,
                    if (touch) "Touch input on: taps click" else "Touch input off: pinch to zoom, drag to look around", touch) {
                    useTouch(!touch)
                    OrbitLink.toast.value = if (touch) "Touch input on: taps click" else "Touch input off: pinch to zoom, drag to look around"
                }
                if (pad) Tool(if (adjusting) Icons.Rounded.Check else Icons.Rounded.OpenWith,
                    if (adjusting) "Done adjusting" else "Move and resize the controls", adjusting) { adjusting = !adjusting }
                Tool(Icons.Rounded.Keyboard, "Keyboard") { fb.keyboard() }
                if (!viewing && !inApp) Tool(Icons.Rounded.Terminal, "Open a terminal here") { screenDo(JSONObject().put("do", "terminal")) }
                if (!viewing && !inApp) Tool(Icons.AutoMirrored.Rounded.OpenInNew, "Move the computer's window here") { screenDo(JSONObject().put("do", "move")) }
                if (!viewing && !inApp) Tool(Icons.Rounded.TextFields, "Text size") {
                    val next = mapOf("S" to "M", "M" to "L", "L" to "S")[layout.optString("text", "M")] ?: "M"
                    layout.put("text", next)
                    OrbitLink.toast.value = "Text size $next"
                    screenDo(JSONObject().put("do", "layout").put("side", layout.optString("side", "right"))
                        .put("orient", if (layout.optBoolean("portrait")) "portrait" else "landscape").put("text", next))
                }
                Tool(Icons.Rounded.Close, "Close") { finish() }
            }
            Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Color(0xF0111214))
                .horizontalScroll(rememberScrollState()).padding(horizontal = 10.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Key("Esc") { type(Rfb.ESC) }
                Key("Tab") { type(Rfb.TAB) }
                Key("Ctrl", ctrl) { ctrl = !ctrl }
                Key("Alt", alt) { alt = !alt }
                Key("↑") { type(Rfb.UP) }
                Key("↓") { type(Rfb.DOWN) }
                Key("←") { type(Rfb.LEFT) }
                Key("→") { type(Rfb.RIGHT) }
                Key("Home") { type(Rfb.HOME) }
                Key("End") { type(Rfb.END) }
                Key("PgUp") { type(Rfb.PGUP) }
                Key("PgDn") { type(Rfb.PGDN) }
                Key("⌫") { type(Rfb.BACKSPACE) }
                Key("⏎") { type(Rfb.ENTER) }
            }
        }
    }

    @Composable
    private fun Tool(icon: ImageVector, label: String, on: Boolean = false, onClick: () -> Unit) = Box(
        Modifier.size(34.dp).clip(RoundedCornerShape(8.dp)).background(if (on) Color(0x33FF5A1F) else Color.Transparent)
            .clickable(onClickLabel = label) {
            Haptics.play(this@ScreenActivity, HapticFeedbackType.VirtualKey); onClick()
        },
        contentAlignment = Alignment.Center,
    ) { Icon(icon, label, tint = if (on) Color(0xFFFF7A45) else Color(0xFFECECEC), modifier = Modifier.size(19.dp)) }

    /** Joystick on the left, mouse buttons and a scroll strip on the right; each can be moved and resized. */
    @Composable
    private fun PadControls() {
        Box(Modifier.fillMaxSize().padding(start = 24.dp, end = 24.dp, bottom = 64.dp, top = 60.dp)) {
            Adjustable("stick", Alignment.BottomStart) { Joystick() }
            Adjustable("wheel", Alignment.BottomEnd, IntOffset(0, -100)) { Wheel() }
            Adjustable("left", Alignment.BottomEnd, IntOffset(-82, 0)) { MouseButton("L", 1) }
            Adjustable("right", Alignment.BottomEnd) { MouseButton("R", 4) }
            if (adjusting) Text("Drag to move · pinch to resize · ✓ when done", color = Color(0xFFECECEC), fontSize = 13.sp,
                modifier = Modifier.align(Alignment.TopCenter).clip(RoundedCornerShape(8.dp)).background(Color(0xE61A1B1E))
                    .padding(horizontal = 12.dp, vertical = 6.dp))
        }
    }

    /** A control placed from `anchor`, moved by `shift` dp by default; while adjusting, drag moves it, pinch resizes. */
    @Composable
    private fun androidx.compose.foundation.layout.BoxScope.Adjustable(
        key: String, anchor: Alignment, shift: IntOffset = IntOffset.Zero, content: @Composable () -> Unit,
    ) {
        val d = LocalDensity.current.density
        var off by remember { mutableStateOf(Offset(prefs.getFloat("pad_${key}_x", shift.x * d), prefs.getFloat("pad_${key}_y", shift.y * d))) }
        var scale by remember { mutableFloatStateOf(prefs.getFloat("pad_${key}_s", 1f)) }
        Box(Modifier.align(anchor).offset { IntOffset(off.x.roundToInt(), off.y.roundToInt()) }
            .graphicsLayer { scaleX = scale; scaleY = scale; alpha = if (adjusting) .85f else 1f }) {
            content()
            if (adjusting) Box(Modifier.matchParentSize().border(1.5.dp, Color(0xFFFF7A45), RoundedCornerShape(12.dp))
                .pointerInput(Unit) {
                    detectTransformGestures { _, pan, zoom, _ ->
                        off += pan * scale  // pan arrives in this control's own (scaled) units
                        scale = (scale * zoom).coerceIn(.6f, 2.2f)
                        prefs.edit().putFloat("pad_${key}_x", off.x).putFloat("pad_${key}_y", off.y)
                            .putFloat("pad_${key}_s", scale).apply()
                    }
                })
        }
    }

    @Composable
    private fun Joystick() {
        var knob by remember { mutableStateOf(Offset.Zero) }  // -1..1 each way
        LaunchedEffect(Unit) {
            var last = 0L
            while (true) withFrameNanos { t ->
                val mag = knob.getDistance().coerceAtMost(1f)
                if (last != 0L && mag > .08f) {  // a small dead zone in the middle
                    val speed = 1700f * mag * mag  // framebuffer px/s: slow and precise near the middle, fast at the edge
                    val dt = (t - last) / 1e9f
                    fb.moveBy(knob.x / mag * speed * dt, knob.y / mag * speed * dt)
                }
                last = t
            }
        }
        Box(Modifier.size(140.dp).clip(CircleShape).background(Color(0x801A1B1E)).border(1.dp, Color(0x40FFFFFF), CircleShape)
            .pointerInput(adjusting) {
                if (adjusting) return@pointerInput
                awaitEachGesture {
                    val down = awaitFirstDown()
                    fun at(p: Offset) {
                        val v = (p - Offset(size.width / 2f, size.height / 2f)) / (size.width / 2f)
                        knob = if (v.getDistance() > 1f) v / v.getDistance() else v
                    }
                    at(down.position); down.consume()
                    while (true) {
                        val c = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
                        if (!c.pressed) break
                        at(c.position); c.consume()
                    }
                    knob = Offset.Zero
                }
            }, contentAlignment = Alignment.Center) {
            Box(Modifier.offset { IntOffset((knob.x * 44.dp.toPx()).roundToInt(), (knob.y * 44.dp.toPx()).roundToInt()) }
                .size(56.dp).clip(CircleShape).background(Color(0xD9ECECEC)))
        }
    }

    /** Held down = button down, so L held + joystick drags. */
    @Composable
    private fun MouseButton(label: String, mask: Int) {
        var down by remember { mutableStateOf(false) }
        Box(Modifier.size(68.dp).clip(CircleShape).background(if (down) Color(0xFFFF5A1F) else Color(0x991A1B1E))
            .border(1.dp, Color(0x40FFFFFF), CircleShape)
            .pointerInput(adjusting) {
                if (adjusting) return@pointerInput
                awaitEachGesture {
                    awaitFirstDown().consume()
                    down = true
                    Haptics.play(this@ScreenActivity, HapticFeedbackType.VirtualKey)
                    fb.button(mask, true)
                    waitForUpOrCancellation()
                    down = false
                    fb.button(mask, false)
                }
            }, contentAlignment = Alignment.Center) {
            Text(label, color = if (down) Color(0xFF111111) else Color(0xFFECECEC), fontSize = 18.sp, fontWeight = FontWeight.W600)
        }
    }

    /** Drag up or down to scroll. */
    @Composable
    private fun Wheel() {
        var acc by remember { mutableFloatStateOf(0f) }
        Box(Modifier.size(width = 150.dp, height = 44.dp).clip(RoundedCornerShape(22.dp)).background(Color(0x991A1B1E))
            .border(1.dp, Color(0x40FFFFFF), RoundedCornerShape(22.dp))
            .pointerInput(adjusting) {
                if (adjusting) return@pointerInput
                detectDragGestures(onDragStart = { acc = 0f }) { ch, d ->
                    ch.consume()
                    acc += d.x - d.y  // up or right = scroll up
                    val step = 18.dp.toPx()
                    while (abs(acc) >= step) { fb.wheel(acc > 0); acc -= if (acc > 0) step else -step }
                }
            }, contentAlignment = Alignment.Center) {
            Text("⇅  scroll", color = Color(0xFFB0B2B6), fontSize = 13.sp)
        }
    }

    @Composable
    private fun Key(label: String, on: Boolean = false, onClick: () -> Unit) = Text(
        label, color = if (on) Color(0xFF111111) else Color(0xFFECECEC), fontSize = 13.sp, fontWeight = FontWeight.W600,
        modifier = Modifier.clip(RoundedCornerShape(7.dp)).background(if (on) Color(0xFFFF5A1F) else Color(0xFF222428))
            .clickable { Haptics.play(this@ScreenActivity, HapticFeedbackType.VirtualKey); onClick() }
            .padding(horizontal = 11.dp, vertical = 7.dp),
    )
}

/**
 * Draws the laptop's framebuffer fitted to the phone. With touch input on, touches are the mouse:
 * tap = click, long-press = right-click, one-finger drag = scroll, two-finger drag = select (left-drag).
 * With it off (the joystick drives the mouse), touches only look: pinch = zoom, drag = move around,
 * double tap = zoom out. A zoomed view follows the cursor.
 * It is also the text target for the soft keyboard (no suggestions, no autocorrect: it's a terminal).
 */
@SuppressLint("ViewConstructor")
class FbView(private val act: ScreenActivity) : View(act) {
    private var rfb: Rfb? = null
    @Volatile private var bmp: Bitmap? = null
    private val m = Matrix()
    private val inv = Matrix()
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
    private var scrollAcc = 0f
    private var dragging = false
    var touchInput = true
    private var zoom = 1f
    private var k = 1f  // framebuffer px -> view px, this frame
    private var tx = 0f
    private var ty = 0f
    private var cx = 0f  // the joystick's cursor, in framebuffer px
    private var cy = 0f
    private var held = 0  // mouse buttons down (RFB mask)
    private val io = java.util.concurrent.Executors.newSingleThreadExecutor()  // pointer events, in order

    init {
        isFocusable = true
        isFocusableInTouchMode = true
        setBackgroundColor(0xFF000000.toInt())
    }

    fun attach(c: Rfb) { rfb = c; cx = c.width / 2f; cy = c.height / 2f; resize(c.width, c.height) }

    /** The joystick: move the cursor by (dx, dy) framebuffer px, dragging if a button is held. */
    fun moveBy(dx: Float, dy: Float) {
        val c = rfb ?: return
        val ox = cx.toInt(); val oy = cy.toInt()
        cx = (cx + dx).coerceIn(0f, c.width - 1f)
        cy = (cy + dy).coerceIn(0f, c.height - 1f)
        if (zoom > 1f) follow()
        if (cx.toInt() != ox || cy.toInt() != oy) pointer()
    }

    fun button(mask: Int, down: Boolean) {
        held = if (down) held or mask else held and mask.inv()
        pointer()
    }

    fun wheel(up: Boolean) {
        val c = rfb ?: return
        val x = cx.toInt(); val y = cy.toInt(); val h = held
        io.execute { c.pointer(h or (if (up) 8 else 16), x, y); c.pointer(h, x, y) }
    }

    private fun pointer() {
        val c = rfb ?: return
        val x = cx.toInt(); val y = cy.toInt(); val h = held
        io.execute { c.pointer(h, x, y) }
    }

    /** Keep the cursor inside the middle of a zoomed view. */
    private fun follow() {
        val vx = tx + cx * k; val vy = ty + cy * k
        val mx = width * .18f; val my = height * .18f
        if (vx < mx) tx += mx - vx else if (vx > width - mx) tx -= vx - (width - mx)
        if (vy < my) ty += my - vy else if (vy > height - my) ty -= vy - (height - my)
        postInvalidate()
    }

    private fun fit(b: Bitmap) = minOf(width / b.width.toFloat(), height / b.height.toFloat())

    fun resize(w: Int, h: Int) {
        bmp = Bitmap.createBitmap(maxOf(1, w), maxOf(1, h), Bitmap.Config.ARGB_8888)
        rfb?.let { blit(0, 0, it.width, it.height) }
    }

    fun blit(x: Int, y: Int, w: Int, h: Int) {
        val c = rfb ?: return
        val b = bmp ?: return
        if (b.width != c.width || b.height != c.height || w <= 0 || h <= 0) return
        b.setPixels(c.pixels, y * c.width + x, c.width, x, y, w, h)
        postInvalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val b = bmp ?: return
        k = fit(b) * zoom
        val cw = b.width * k; val ch = b.height * k
        tx = if (cw <= width) (width - cw) / 2 else tx.coerceIn(width - cw, 0f)
        ty = if (ch <= height) (height - ch) / 2 else ty.coerceIn(height - ch, 0f)
        m.reset()
        m.postScale(k, k)
        m.postTranslate(tx, ty)
        m.invert(inv)
        canvas.drawBitmap(b, m, paint)
    }

    private fun fbPoint(x: Float, y: Float): Pair<Int, Int> {
        val p = floatArrayOf(x, y)
        inv.mapPoints(p)
        return p[0].toInt() to p[1].toInt()
    }

    private fun click(e: MotionEvent, button: Int) {
        val c = rfb ?: return
        val (x, y) = fbPoint(e.x, e.y)
        cx = x.toFloat(); cy = y.toFloat()
        thread { c.pointer(0, x, y); c.pointer(button, x, y); c.pointer(0, x, y) }
    }

    private val scaler = android.view.ScaleGestureDetector(act, object : android.view.ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: android.view.ScaleGestureDetector): Boolean {
            val b = bmp ?: return true
            val nz = (zoom * d.scaleFactor).coerceIn(1f, 6f)
            val fx = (d.focusX - tx) / k; val fy = (d.focusY - ty) / k  // the framebuffer point under the fingers stays put
            zoom = nz
            k = fit(b) * zoom
            tx = d.focusX - fx * k; ty = d.focusY - fy * k
            invalidate()
            return true
        }
    })

    private val gestures = GestureDetector(act, object : GestureDetector.SimpleOnGestureListener() {
        override fun onSingleTapConfirmed(e: MotionEvent): Boolean { if (touchInput) click(e, 1); return true }
        override fun onDoubleTap(e: MotionEvent): Boolean { if (!touchInput) { zoom = 1f; invalidate() }; return true }
        override fun onLongPress(e: MotionEvent) {
            if (touchInput) { Haptics.play(act, HapticFeedbackType.LongPress); click(e, 4) }
        }
        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            if (e2.pointerCount > 1) return false
            if (!touchInput) { tx -= dx; ty -= dy; invalidate(); return true }  // looking around a zoomed screen
            val c = rfb ?: return true
            scrollAcc += dy
            val step = 48f * resources.displayMetrics.density / 2
            val (x, y) = fbPoint(e2.x, e2.y)
            while (abs(scrollAcc) >= step) {
                val btn = if (scrollAcc > 0) 16 else 8 // finger up = content up = wheel down
                thread { c.pointer(btn, x, y); c.pointer(0, x, y) }
                scrollAcc -= if (scrollAcc > 0) step else -step
            }
            return true
        }
    })

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (!touchInput) {
            scaler.onTouchEvent(e)
            if (!scaler.isInProgress) gestures.onTouchEvent(e)
            return true
        }
        val c = rfb
        if (c != null && e.pointerCount == 2 && e.actionMasked == MotionEvent.ACTION_MOVE) {
            val (x, y) = fbPoint((e.getX(0) + e.getX(1)) / 2, (e.getY(0) + e.getY(1)) / 2)
            dragging = true
            thread { c.pointer(1, x, y) }
            return true
        }
        if (dragging && (e.actionMasked == MotionEvent.ACTION_UP || e.actionMasked == MotionEvent.ACTION_POINTER_UP)) {
            dragging = false
            val (x, y) = fbPoint(e.x, e.y)
            c?.let { thread { it.pointer(0, x, y) } }
            return true
        }
        if (e.actionMasked == MotionEvent.ACTION_DOWN) scrollAcc = 0f
        return gestures.onTouchEvent(e) || super.onTouchEvent(e)
    }

    fun keyboard() {
        requestFocus()
        val imm = context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        imm.showSoftInput(this, InputMethodManager.SHOW_IMPLICIT)
    }

    override fun onCheckIsTextEditor() = true

    override fun onCreateInputConnection(out: EditorInfo): InputConnection {
        out.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or
            InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        out.imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN or EditorInfo.IME_ACTION_NONE
        return object : BaseInputConnection(this, false) {
            override fun commitText(text: CharSequence, newCursorPosition: Int): Boolean {
                text.codePoints().forEach { act.type(Rfb.keysym(it)) }
                return true
            }

            override fun deleteSurroundingText(before: Int, after: Int): Boolean {
                repeat(maxOf(1, before)) { act.type(Rfb.BACKSPACE) }
                return true
            }

            override fun sendKeyEvent(event: KeyEvent): Boolean {
                if (event.action == KeyEvent.ACTION_DOWN) keySym(event)?.let { act.type(it) }
                return true
            }
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK) return super.onKeyDown(keyCode, event)
        val sym = keySym(event) ?: return super.onKeyDown(keyCode, event)
        act.type(sym)
        return true
    }

    private fun keySym(e: KeyEvent): Int? = when (e.keyCode) {
        KeyEvent.KEYCODE_DEL -> Rfb.BACKSPACE
        KeyEvent.KEYCODE_FORWARD_DEL -> Rfb.DELETE
        KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> Rfb.ENTER
        KeyEvent.KEYCODE_TAB -> Rfb.TAB
        KeyEvent.KEYCODE_ESCAPE -> Rfb.ESC
        KeyEvent.KEYCODE_DPAD_UP -> Rfb.UP
        KeyEvent.KEYCODE_DPAD_DOWN -> Rfb.DOWN
        KeyEvent.KEYCODE_DPAD_LEFT -> Rfb.LEFT
        KeyEvent.KEYCODE_DPAD_RIGHT -> Rfb.RIGHT
        else -> e.unicodeChar.takeIf { it > 0 }?.let { Rfb.keysym(it) }
    }
}

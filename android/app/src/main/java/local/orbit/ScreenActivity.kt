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
import androidx.compose.material.icons.rounded.Close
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
 */
class ScreenActivity : ComponentActivity() {
    private val viewing by lazy { intent.getBooleanExtra("view", false) }
    private lateinit var fb: FbView
    private var rfb: Rfb? = null
    private var status by mutableStateOf("Connecting…")
    private var ctrl by mutableStateOf(false)
    private var alt by mutableStateOf(false)
    private var layout = JSONObject()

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
        val root = FrameLayout(this)
        root.addView(fb)
        root.addView(ComposeView(this).apply { setContent { Overlay() } })
        setContentView(root)
        start()
    }

    private fun start() {
        status = "Connecting…"
        OrbitLink.request(JSONObject().put("t", "screen").put("do", if (viewing) "view" else "status")) { r ->
            layout = r.optJSONObject("layout") ?: JSONObject()
            runOnUiThread {
                requestedOrientation = if (!viewing && layout.optBoolean("portrait")) ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
                else ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            }
            if (viewing && !r.optBoolean("viewing")) {
                status = r.optString("error").ifEmpty { "Couldn't show the laptop's screen" }; return@request
            }
            if (!viewing && !r.optBoolean("on")) { status = "The second screen is off. Turn it on from Home."; return@request }
            val tls = OrbitLink.pinnedTls() ?: run { status = "Pair with the laptop first"; return@request }
            thread(name = "rfb") {
                val c = Rfb(OrbitLink.host(), r.optInt("port", 47393), r.optString("user"), r.optString("password"), tls)
                try {
                    c.connect()
                } catch (e: Exception) {
                    status = e.message ?: "Couldn't reach the laptop's screen"
                    return@thread
                }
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

    override fun onDestroy() {
        rfb?.close()
        if (viewing && isFinishing) OrbitLink.request(JSONObject().put("t", "screen").put("on", false)) {}  // stop sharing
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
        if (!r.optBoolean("ok")) OrbitLink.toast.value = r.optString("error").ifEmpty { "The laptop couldn't do that" }
    }

    @Composable
    private fun Overlay() {
        Box(Modifier.fillMaxSize()) {
            if (status.isNotEmpty()) Column(Modifier.align(Alignment.Center).clip(RoundedCornerShape(14.dp))
                .background(Color(0xEE1A1B1E)).padding(18.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(status, color = Color(0xFFECECEC))
                if (status == "Disconnected" || !status.endsWith("…")) Text("Try again", color = Color(0xFFFF7A45),
                    fontWeight = FontWeight.W600, modifier = Modifier.padding(top = 10.dp).clickable { start() })
            }
            Row(Modifier.align(Alignment.TopEnd).padding(top = 10.dp, end = 12.dp).clip(RoundedCornerShape(11.dp))
                .background(Color(0xE61A1B1E)).padding(4.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                Tool(Icons.Rounded.Keyboard, "Keyboard") { fb.keyboard() }
                if (!viewing) Tool(Icons.Rounded.Terminal, "Open a terminal here") { screenDo(JSONObject().put("do", "terminal")) }
                if (!viewing) Tool(Icons.AutoMirrored.Rounded.OpenInNew, "Move the laptop's window here") { screenDo(JSONObject().put("do", "move")) }
                if (!viewing) Tool(Icons.Rounded.TextFields, "Text size") {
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
    private fun Tool(icon: ImageVector, label: String, onClick: () -> Unit) = Box(
        Modifier.size(34.dp).clip(RoundedCornerShape(8.dp)).clickable(onClickLabel = label) {
            fb.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY); onClick()
        },
        contentAlignment = Alignment.Center,
    ) { Icon(icon, label, tint = Color(0xFFECECEC), modifier = Modifier.size(19.dp)) }

    @Composable
    private fun Key(label: String, on: Boolean = false, onClick: () -> Unit) = Text(
        label, color = if (on) Color(0xFF111111) else Color(0xFFECECEC), fontSize = 13.sp, fontWeight = FontWeight.W600,
        modifier = Modifier.clip(RoundedCornerShape(7.dp)).background(if (on) Color(0xFFFF5A1F) else Color(0xFF222428))
            .clickable { fb.performHapticFeedback(android.view.HapticFeedbackConstants.KEYBOARD_TAP); onClick() }
            .padding(horizontal = 11.dp, vertical = 7.dp),
    )
}

/**
 * Draws the laptop's framebuffer fitted to the phone and turns touches into the mouse:
 * tap = click, long-press = right-click, one-finger drag = scroll, two-finger drag = select (left-drag).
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

    init {
        isFocusable = true
        isFocusableInTouchMode = true
        setBackgroundColor(0xFF000000.toInt())
    }

    fun attach(c: Rfb) { rfb = c; resize(c.width, c.height) }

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
        val k = minOf(width / b.width.toFloat(), height / b.height.toFloat())
        m.reset()
        m.postScale(k, k)
        m.postTranslate((width - b.width * k) / 2, (height - b.height * k) / 2)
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
        thread { c.pointer(0, x, y); c.pointer(button, x, y); c.pointer(0, x, y) }
    }

    private val gestures = GestureDetector(act, object : GestureDetector.SimpleOnGestureListener() {
        override fun onSingleTapConfirmed(e: MotionEvent): Boolean { click(e, 1); return true }
        override fun onLongPress(e: MotionEvent) { performHapticFeedback(HAPTIC_FEEDBACK_ENABLED); click(e, 4) }
        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            if (e2.pointerCount > 1) return false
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

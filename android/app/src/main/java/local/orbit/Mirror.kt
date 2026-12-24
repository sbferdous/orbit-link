package local.orbit

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Path
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.PowerManager
import android.os.Looper
import android.util.DisplayMetrics
import android.view.Display
import android.view.KeyEvent
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import androidx.core.content.ContextCompat
import kotlinx.coroutines.flow.MutableStateFlow
import okio.Buffer
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject

/**
 * This phone's screen on the computer, without wireless debugging: Android's own screen sharing, encoded as H.264
 * and sent over the link. The computer's mouse and keyboard act through ControlService, and only while the screen is shared.
 */
object Mirror {
    private const val CH = "mirror"
    private const val ASK = 7002  // notification id
    private val main = Handler(Looper.getMainLooper())

    /** The computer is waiting for the screen; cleared when it stops or the link drops. */
    @Volatile var wanted = false
        private set
    @Volatile private var asked = false
    @Volatile var max = 1600
        private set
    @Volatile var fps = 60
        private set

    fun request(c: Context, m: JSONObject): JSONObject {
        if (!m.optBoolean("on")) {
            stop(c)
            return JSONObject().put("ok", true)
        }
        max = m.optInt("max", 1600).coerceIn(480, 3840)
        fps = m.optInt("fps", 60).coerceIn(10, 120)
        val nm = c.getSystemService(NotificationManager::class.java)
        // Android lets an app open its question from the background only with its Accessibility service on
        val from = ControlService.self ?: c.takeIf { OrbitLink.foreground }
        if (from == null && !nm.areNotificationsEnabled())
            return JSONObject().put("ok", false).put("msg", "Open Orbit Link on the phone, then try again")
        wanted = true
        asked = false
        val ask = Intent(c, MirrorActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        main.post { if (from != null) runCatching { from.startActivity(ask) } }
        channel(c)
        main.postDelayed({  // not allowed to open it, or blocked without an error: a notification to tap instead
            if (wanted && !asked) nm.notify(ASK, Notification.Builder(c, CH).setSmallIcon(R.drawable.ic_stat_orbit)
                .setContentTitle("Show this screen on ${OrbitLink.laptopName.value}?").setContentText("Tap to choose")
                .setContentIntent(PendingIntent.getActivity(c, ASK, ask, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true).build())
        }, if (from == null) 0 else 1000)
        return JSONObject().put("ok", true)
    }

    /** The question is on screen. */
    fun asking(c: Context) {
        asked = true
        c.getSystemService(NotificationManager::class.java).cancel(ASK)
    }

    fun channel(c: Context) = c.getSystemService(NotificationManager::class.java)
        .createNotificationChannel(NotificationChannel(CH, "Screen on the computer", NotificationManager.IMPORTANCE_HIGH))

    fun sharing(c: Context): Notification = Notification.Builder(c, CH).setSmallIcon(R.drawable.ic_stat_orbit)
        .setContentTitle("${OrbitLink.laptopName.value.ifEmpty { "Your computer" }} is showing this screen")
        .setOnlyAlertOnce(true).setOngoing(true)
        .addAction(Notification.Action.Builder(null, "Stop", PendingIntent.getService(c, 0,
            Intent(c, MirrorService::class.java).setAction(MirrorService.STOP), PendingIntent.FLAG_IMMUTABLE)).build())
        .build()

    fun stop(c: Context) {
        wanted = false
        c.getSystemService(NotificationManager::class.java).cancel(ASK)
        c.stopService(Intent(c, MirrorService::class.java))
    }

    /** Tells the computer the sharing ended, and why; no reason = the computer stopped it and knows. */
    fun ended(why: String) {
        if (why.isEmpty()) return
        wanted = false
        OrbitLink.send(JSONObject().put("t", "mirror").put("state", "off").put("why", why))
    }

    /** Mouse and keyboard from the computer. Ignored unless the user is sharing the screen right now. */
    fun input(m: JSONObject) {
        if (MirrorService.self == null) return
        main.post {
            val s = ControlService.self ?: return@post
            when (m.optString("t")) {
                "touch" -> s.touch(m.optString("a"), m.optDouble("x", 0.0).toFloat(), m.optDouble("y", 0.0).toFloat())
                "nav" -> s.nav(m.optString("k"))
                "type" -> s.type(m.optString("s").take(5000), m.optString("k"))
            }
        }
    }
}

/** Invisible: only there to show Android's "share your screen?" question. */
class MirrorActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!Mirror.wanted) { finish(); return }  // the computer gave up before the notification was tapped
        Mirror.asking(this)
        if (savedInstanceState != null) return  // turned while the question was open: the answer still comes here
        val mgr = getSystemService(MediaProjectionManager::class.java)
        // Android 14+: ask for the whole screen directly, instead of "one app or everything?"
        @Suppress("DEPRECATION")
        startActivityForResult(if (Build.VERSION.SDK_INT >= 34)
            mgr.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay()) else mgr.createScreenCaptureIntent(), 1)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (resultCode != RESULT_OK || data == null) Mirror.ended("Declined on the phone")
        else if (Mirror.wanted) ContextCompat.startForegroundService(this, Intent(this, MirrorService::class.java).putExtra("data", data))
        finish()
    }
}

/** When the Wi-Fi can't keep up, skip pictures up to the next complete one instead of falling behind. */
internal class FrameGate(private val limit: Long) {
    var dropping = false
        private set

    fun pass(key: Boolean, queued: Long): Boolean {
        if (queued > limit) dropping = true
        else if (key) dropping = false
        return !dropping
    }
}

/** True once 8 pictures in a row left the encoder more than 250 ms after they were on screen: this phone can't encode
 *  that size fast enough, and the delay would only grow. */
internal class Lag {
    private var late = 0

    fun behind(ageMs: Long): Boolean {
        late = if (ageMs in 251..60_000) late + 1 else 0  // beyond a minute: a phone with another clock, not a delay
        return late >= 8
    }
}

/** The stream's size: the screen scaled so its longer side is at most `max`, in the multiples of 8 encoders want. */
internal fun fit(w: Int, h: Int, max: Int): Pair<Int, Int> {
    val k = minOf(1f, max.toFloat() / maxOf(w, h))
    return ((w * k).toInt() / 8 * 8).coerceAtLeast(8) to ((h * k).toInt() / 8 * 8).coerceAtLeast(8)
}

/** Captures and encodes the screen while the computer watches. Nothing runs otherwise. */
class MirrorService : Service() {
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var codec: MediaCodec? = null
    private var shown = 0 to 0  // the real screen size being streamed
    private var awake: PowerManager.WakeLock? = null
    private var why = ""
    private val thread = HandlerThread("mirror").apply { start() }
    private val work = Handler(thread.looper)
    // shortcut: video shares one connection with files, so a big upload while mirroring drops pictures; give video its own when that matters
    private val gate = FrameGate(1024 * 1024)

    private var limit = 0  // longest side now; goes down on phones that can't keep up
    private var lag = Lag()

    private val rotated = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(id: Int) {}
        override fun onDisplayRemoved(id: Int) {}
        override fun onDisplayChanged(id: Int) {
            if (id == Display.DEFAULT_DISPLAY && codec != null && screen(this@MirrorService).let { it.widthPixels to it.heightPixels } != shown) {
                // after the rotation animation: resized in the middle of it, the computer's picture stayed mostly black
                work.removeCallbacks(turned)
                work.postDelayed(turned, 600)
            }
        }
    }
    private val turned = Runnable { open() }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        @Suppress("DEPRECATION") val data = intent?.getParcelableExtra<Intent>("data")
        if (data == null || projection != null) {
            if (intent?.action == STOP) why = "Stopped on the phone"
            if (data == null) stopSelf()
            return START_NOT_STICKY
        }
        Mirror.channel(this)
        startForeground(NOTE, Mirror.sharing(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        self = this
        val p = getSystemService(MediaProjectionManager::class.java).getMediaProjection(Activity.RESULT_OK, data)
        if (p == null) why = "Android didn't allow the screen to be shared"
        if (p == null || !Mirror.wanted) { stopSelf(); return START_NOT_STICKY }
        projection = p
        // a screen that times out turns the computer's picture black, then locks and ends the sharing
        @Suppress("DEPRECATION")  // the only way to hold the screen on without a window of our own; dimmed is enough
        awake = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.SCREEN_DIM_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "orbit:mirror").apply { acquire() }
        p.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {  // the status bar chip, another app sharing, or (Android 15+) the phone locking
                if (why.isEmpty()) why = "Screen sharing stopped on the phone. It also stops when the phone locks"
                stopSelf()
            }
        }, work)
        limit = Mirror.max
        work.post { open() }
        getSystemService(DisplayManager::class.java).registerDisplayListener(rotated, work)
        return START_NOT_STICKY
    }

    /** Starts the encoder at the screen's current size; again after a rotation, or smaller when it can't keep up. */
    private fun open() {
        val p = projection ?: return
        val m = screen(this)
        val old = codec
        // a cheap phone's encoder may refuse the size asked for: try smaller ones
        for (max in (listOf(limit) + SIZES).filter { it <= limit }.distinct()) {
            val (w, h) = fit(m.widthPixels, m.heightPixels, max)
            val c = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            val surface = runCatching {
                c.setCallback(Output(c), work)
                c.configure(format(w, h), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                c.createInputSurface().also { c.start() }
            }.getOrElse { c.release(); null } ?: continue
            codec = c
            limit = max
            lag = Lag()
            shown = m.widthPixels to m.heightPixels
            announce(w, h)
            // Android allows one virtual display per "Start now", so it's kept and resized. Without a surface meanwhile, so
            // the new one gets the whole screen drawn into it, not only what changes next
            display?.let { it.setSurface(null); it.resize(w, h, m.densityDpi); it.surface = surface }
                ?: run { display = p.createVirtualDisplay("Orbit Link", w, h, m.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, surface, null, work) }
            old?.let { runCatching { it.stop() }; it.release() }
            return
        }
        why = "This phone couldn't encode its screen"
        stopSelf()
    }

    private var size = 0 to 0
    private fun announce(w: Int, h: Int) {
        size = w to h
        OrbitLink.send(JSONObject().put("t", "mirror").put("state", "on").put("w", w).put("h", h).put("touch", ControlService.self != null))
    }

    /** Control was switched on or off while sharing. */
    fun controlChanged() { if (size.first > 0) announce(size.first, size.second) }

    private fun format(w: Int, h: Int) = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h).apply {
        setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
        setInteger(MediaFormat.KEY_BIT_RATE, 8_000_000)
        setInteger(MediaFormat.KEY_FRAME_RATE, Mirror.fps)
        setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, Mirror.fps.toFloat())
        setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 10)
        setInteger(MediaFormat.KEY_LATENCY, 1)
        setInteger(MediaFormat.KEY_PRIORITY, 0)  // realtime
        setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)  // or every picture waits for the next one
        setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 100_000)  // µs: a still screen sharpens, then sends nothing
    }

    private inner class Output(private val mine: MediaCodec) : MediaCodec.Callback() {
        private var head = ByteString.EMPTY  // SPS/PPS: goes in front of every complete picture

        override fun onInputBufferAvailable(c: MediaCodec, i: Int) {}
        override fun onOutputFormatChanged(c: MediaCodec, f: MediaFormat) {}

        override fun onOutputBufferAvailable(c: MediaCodec, i: Int, info: MediaCodec.BufferInfo) {
            if (c !== codec) return  // the encoder from before a rotation
            val buf = c.getOutputBuffer(i) ?: return
            buf.position(info.offset).limit(info.offset + info.size)
            if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0) head = buf.toByteString()
            else if (info.size > 0) {
                val age = System.nanoTime() / 1_000_000 - info.presentationTimeUs / 1000
                if (lag.behind(age)) {
                    SIZES.firstOrNull { it < limit }?.let {
                        c.releaseOutputBuffer(i, false)
                        limit = it
                        return open()  // the new encoder also starts without the old one's waiting pictures
                    }
                }
                val key = info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0
                val queued = OrbitLink.queued()
                if (gate.pass(key, queued)) {
                    val b = Buffer().writeUtf8(HEAD).writeShort(age.coerceIn(0, 65_535).toInt())
                    if (key) b.write(head)
                    b.write(buf)
                    OrbitLink.sendFrame(b.readByteString())
                } else if (queued < 128 * 1024) {
                    c.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) })
                }
            }
            c.releaseOutputBuffer(i, false)
        }

        override fun onError(c: MediaCodec, e: MediaCodec.CodecException) {
            if (mine !== codec) return
            why = "The phone's video encoder stopped"
            stopSelf()
        }
    }

    override fun onDestroy() {
        self = null
        awake?.release()
        getSystemService(DisplayManager::class.java).unregisterDisplayListener(rotated)
        Mirror.ended(why)
        if (!OrbitLink.foreground && !OrbitLink.keepAlive) OrbitLink.disconnect()  // only the sharing kept it open
        work.post {
            display?.release()
            codec?.let { runCatching { it.stop() }; it.release() }
            codec = null
            projection?.stop()
            thread.quitSafely()
        }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val STOP = "local.orbit.STOP_MIRROR"
        const val HEAD = "mirrorscreen"  // 12 bytes, where a file chunk has its id
        private const val NOTE = 7001
        private val SIZES = listOf(1280, 960, 720)
        @Volatile var self: MirrorService? = null
            private set

        @Suppress("DEPRECATION")
        fun screen(c: Context) = DisplayMetrics().also {
            c.getSystemService(DisplayManager::class.java).getDisplay(Display.DEFAULT_DISPLAY).getRealMetrics(it)
        }
    }
}

/** Plays the computer's mouse and keyboard on the phone. It listens to no events, so it sees nothing by itself. */
class ControlService : AccessibilityService() {
    override fun onServiceConnected() { self = this; on.value = true; MirrorService.self?.controlChanged() }
    override fun onUnbind(intent: Intent?): Boolean { self = null; on.value = false; MirrorService.self?.controlChanged(); return false }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    // ----- touch: one finger, sent on in short pieces while it moves, so a drag follows the mouse
    private class Step(val a: String, val x: Float, val y: Float)
    private val steps = ArrayDeque<Step>()
    private var stroke: GestureDescription.StrokeDescription? = null  // the finger that's down
    private var last = 0f to 0f
    private var busy = false

    /** x and y are 0..1 of the screen. */
    fun touch(a: String, x: Float, y: Float) {
        typed.clear()  // a tap may move the cursor
        val m = MirrorService.screen(this)
        // whole pixels: the next piece must start exactly where this one ended
        steps.add(Step(a, (x.coerceIn(0f, 1f) * (m.widthPixels - 1)).toInt().toFloat(), (y.coerceIn(0f, 1f) * (m.heightPixels - 1)).toInt().toFloat()))
        pump()
    }

    private fun pump() {
        if (busy) return
        if (stroke == null) while (steps.isNotEmpty() && steps.first().a != "down") steps.removeFirst()
        if (steps.isEmpty()) return
        val before = stroke
        val path = Path()
        if (before == null) steps.removeFirst().let { last = it.x to it.y }
        path.moveTo(last.first, last.second)
        var up = false
        var moved = false
        while (steps.isNotEmpty() && !up) {
            val s = steps.removeFirst()
            if (s.x to s.y != last) { path.lineTo(s.x, s.y); moved = true }
            last = s.x to s.y
            up = s.a == "up"
        }
        // Android calls a piece without movement a failure, drops the gesture and leaves the finger pressed
        if (before != null && !moved && !up) return
        val next = if (before == null) GestureDescription.StrokeDescription(path, 0, if (up) 40 else 10, !up)
        else before.continueStroke(path, 0, 10, !up)
        busy = true
        val done = object : GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) { busy = false; stroke = if (up) null else next; pump() }
            override fun onCancelled(g: GestureDescription?) { busy = false; stroke = null; pump() }  // a real finger took over
        }
        if (!dispatchGesture(GestureDescription.Builder().addStroke(next).build(), done, null)) done.onCancelled(null)
    }

    fun nav(k: String) {
        performGlobalAction(when (k) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "shade" -> GLOBAL_ACTION_NOTIFICATIONS
            else -> return
        })
    }

    private val typed = Typed()

    /** Text, or one named key, into the field that has the cursor. */
    fun type(s: String, k: String) {
        val code = KEYS[k]
        if (Build.VERSION.SDK_INT >= 33) {
            val ic = inputMethod?.currentInputConnection ?: return
            if (s.isNotEmpty()) { ic.commitText(s, 1, null); typed.remember(s) }
            else if (k == "backspace") erase(ic)
            else if (code != null) { typed.clear(); for (a in listOf(KeyEvent.ACTION_DOWN, KeyEvent.ACTION_UP)) ic.sendKeyEvent(KeyEvent(a, code)) }
            return
        }
        typeBefore13(s, k)
    }

    /** As text edits, not a key press: key presses take another route and can overtake the letters around them. */
    @androidx.annotation.RequiresApi(33)
    private fun erase(ic: android.accessibilityservice.InputMethod.AccessibilityInputConnection) {
        // letters just sent may not be in the field yet (a slow phone): delete from what we typed, in order with it
        typed.takeLast()?.let { delete(ic, it); return }
        val t = ic.getSurroundingText(2, 0, 0)
        when {
            t == null -> for (a in listOf(KeyEvent.ACTION_DOWN, KeyEvent.ACTION_UP)) ic.sendKeyEvent(KeyEvent(a, KeyEvent.KEYCODE_DEL))
            t.selectionStart != t.selectionEnd -> ic.commitText("", 1, null)
            else -> t.text.substring(0, t.selectionStart).let { b ->
                if (b.isNotEmpty()) delete(ic, b.length - b.offsetByCodePoints(b.length, -1))  // a whole emoji
            }
        }
    }

    /** Android deletes around the word the phone's keyboard is still writing, not in it: writing nothing ends that word first. */
    @androidx.annotation.RequiresApi(33)
    private fun delete(ic: android.accessibilityservice.InputMethod.AccessibilityInputConnection, chars: Int) {
        ic.commitText("", 1, null)
        ic.deleteSurroundingText(chars, 0)
    }

    private fun typeBefore13(s: String, k: String) {
        val n = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)?.takeIf { it.isEditable } ?: return
        if (n.isPassword) return  // before Android 13 the text reads back as dots, and setting it would save the dots
        if (k == "enter" && Build.VERSION.SDK_INT >= 30 && !n.isMultiLine) {
            n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
            return
        }
        val old = if (n.isShowingHintText) "" else n.text?.toString() ?: ""
        val (from, to) = listOf(n.textSelectionStart, n.textSelectionEnd).map { if (it in 0..old.length) it else old.length }.sorted()
        val (text, at) = edit(old, from, to, if (k == "enter") "\n" else s, k == "backspace")
        n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        })
        n.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, at)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, at)
        })
    }

    companion object {
        @Volatile var self: ControlService? = null
            private set
        val on = MutableStateFlow(false)
        private val KEYS = mapOf("enter" to KeyEvent.KEYCODE_ENTER, "backspace" to KeyEvent.KEYCODE_DEL, "delete" to KeyEvent.KEYCODE_FORWARD_DEL,
            "tab" to KeyEvent.KEYCODE_TAB, "left" to KeyEvent.KEYCODE_DPAD_LEFT, "right" to KeyEvent.KEYCODE_DPAD_RIGHT,
            "up" to KeyEvent.KEYCODE_DPAD_UP, "down" to KeyEvent.KEYCODE_DPAD_DOWN, "lineend" to KeyEvent.KEYCODE_MOVE_END,
            "linestart" to KeyEvent.KEYCODE_MOVE_HOME)
    }
}

/** Replaces from..to with `s` (or deletes the selection or one character before it); returns the text and the cursor. */
/** What was typed in the last moments, so a backspace right after it knows what it deletes. */
internal class Typed(private val now: () -> Long = System::currentTimeMillis) {
    private val b = StringBuilder()
    private var at = 0L

    fun remember(s: String) { if (now() - at > 3000) b.clear(); b.append(s); at = now() }
    fun clear() = b.clear()

    /** Length (in chars) of the last code point typed recently, removed from the record; null when nothing is. */
    fun takeLast(): Int? {
        if (b.isEmpty() || now() - at > 3000) { b.clear(); return null }
        val n = b.length - b.offsetByCodePoints(b.length, -1)
        b.setLength(b.length - n); at = now()
        return n
    }
}

internal fun edit(old: String, from: Int, to: Int, s: String, backspace: Boolean): Pair<String, Int> {
    val start = if (backspace && from == to && from > 0) old.offsetByCodePoints(from, -1) else from
    val add = if (backspace) "" else s
    return old.substring(0, start) + add + old.substring(to) to start + add.length
}

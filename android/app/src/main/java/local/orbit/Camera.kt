package local.orbit

import android.Manifest
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Rect
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Log
import android.util.Range
import android.view.Surface
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Cameraswitch
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import okio.Buffer
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import kotlin.math.abs

/**
 * This phone as the computer's webcam, over Orbit Link's own link. The camera runs only while CameraActivity is on the
 * phone's screen: nobody is filmed by a phone that doesn't show it.
 */
object Webcam {
    private const val ASK = 7003
    private val main = Handler(Looper.getMainLooper())

    @Volatile var wanted: JSONObject? = null
        private set

    fun request(c: Context, m: JSONObject): JSONObject {
        if (!m.optBoolean("on")) {
            wanted = null
            main.post { CameraActivity.self?.finish() }
            return JSONObject().put("ok", true)
        }
        wanted = m
        CameraActivity.self?.let { a -> main.post { a.restart() }; return JSONObject().put("ok", true) }  // new settings
        val nm = c.getSystemService(NotificationManager::class.java)
        val from = ControlService.self ?: c.takeIf { OrbitLink.foreground }
        if (from == null && !nm.areNotificationsEnabled()) return JSONObject().put("ok", false).put("msg", "Open Orbit Link on the phone, then try again")
        val open = Intent(c, CameraActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        main.post { if (from != null) runCatching { from.startActivity(open) } }
        Mirror.channel(c)
        main.postDelayed({
            if (wanted != null && CameraActivity.self == null) nm.notify(ASK, Notification.Builder(c, "mirror").setSmallIcon(R.drawable.ic_stat_orbit)
                .setContentTitle("Use this phone as ${OrbitLink.laptopName.value.ifEmpty { "your computer" }}'s camera?").setContentText("Tap to start")
                .setContentIntent(PendingIntent.getActivity(c, ASK, open, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true).build())
        }, if (from == null) 0 else 1200)
        return JSONObject().put("ok", true)
    }

    fun shown(c: Context) = c.getSystemService(NotificationManager::class.java).cancel(ASK)

    fun ended(why: String) {
        if (wanted == null) return  // the computer stopped it and knows
        wanted = null
        OrbitLink.send(JSONObject().put("t", "mirror").put("state", "off").put("why", why))
    }
}

/** How far (degrees, clockwise) a camera's picture must be turned to stand upright, for a screen turned by `display`. */
internal fun upright(sensor: Int, display: Int, front: Boolean) = (sensor + (if (front) display else -display)).mod(360)

/** The camera size nearest to 16:9 with this longer side, never larger. */
internal fun cameraSize(sizes: List<Pair<Int, Int>>, max: Int): Pair<Int, Int> =
    sizes.filter { it.first <= max && it.second <= it.first }.minByOrNull { (w, h) -> abs(w.toFloat() / h - 16f / 9) * 4000 + (max - w) } ?: sizes.minBy { it.first }

class CameraActivity : ComponentActivity() {
    private val thread = HandlerThread("camera").apply { start() }
    private val work = Handler(thread.looper)
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var codec: MediaCodec? = null
    private val gate = FrameGate(1024 * 1024)
    private var front by mutableStateOf(true)
    private var live by mutableStateOf(false)
    private var turn = -1

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val m = Webcam.wanted ?: return finish()
        self = this
        Webcam.shown(this)
        front = m.optInt("facing") == 0
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent { OrbitTheme { CameraScreen(front, live, { flip() }) { finish() } } }
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
    }

    override fun onRequestPermissionsResult(code: Int, names: Array<String>, got: IntArray) {
        super.onRequestPermissionsResult(code, names, got)
        if (got.firstOrNull() == PackageManager.PERMISSION_GRANTED) work.post { open() }
        else { Webcam.ended("The phone didn't allow its camera"); finish() }
    }

    override fun onStart() {
        super.onStart()
        Watching.start(this)  // or the link drops under this page
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) work.post { open() }
    }

    override fun onStop() {  // covered or closed: Android takes the camera away then anyway
        Watching.stop()
        super.onStop()
        work.post { close() }
        if (!isFinishing && !isChangingConfigurations) { Webcam.ended("The camera page was closed on the phone"); finish() }
    }

    override fun onDestroy() {
        if (self === this) self = null
        Webcam.ended("Stopped on the phone")
        work.post { close(); thread.quitSafely() }
        super.onDestroy()
    }

    override fun onConfigurationChanged(c: android.content.res.Configuration) {
        super.onConfigurationChanged(c)
        work.post { announce() }
    }

    fun restart() {
        front = (Webcam.wanted ?: return).optInt("facing") == 0
        work.post { open() }
    }

    private fun flip() {
        front = !front
        Webcam.wanted?.put("facing", if (front) 0 else 1)
        work.post { open() }
    }

    private fun close() {
        runCatching { session?.close() }; session = null
        device?.close(); device = null
        codec?.let { runCatching { it.stop() }; it.release() }; codec = null
        turn = -1
    }

    private fun fail(why: String) { Webcam.ended(why); runOnUiThread { finish() } }

    private var size = 0 to 0
    private var sensor = 90

    private fun announce() {
        if (size.first == 0) return
        @Suppress("DEPRECATION") val d = windowManager.defaultDisplay.rotation * 90
        val t = upright(sensor, d, front)
        if (t == turn) return
        turn = t
        OrbitLink.send(JSONObject().put("t", "mirror").put("state", "on").put("w", size.first).put("h", size.second).put("turn", t).put("front", front))
    }

    /** Phones' camera drivers throw all sorts (camera taken, service restarting): the page closes and says so, the app stays up. */
    private fun open() = runCatching { begin() }.getOrElse { Log.w("Orbit", "camera: $it"); close(); fail("The phone's camera didn't start") }

    @Suppress("MissingPermission")  // asked in onCreate
    private fun begin() {
        close()
        val m = Webcam.wanted ?: return
        val cams = getSystemService(CameraManager::class.java)
        val want = if (front) CameraCharacteristics.LENS_FACING_FRONT else CameraCharacteristics.LENS_FACING_BACK
        val ids = runCatching { cams.cameraIdList.toList() }.getOrDefault(emptyList())
        val id = ids.firstOrNull { cams.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == want } ?: ids.firstOrNull() ?: return fail("This phone has no camera")
        val about = cams.getCameraCharacteristics(id)
        sensor = about.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        val sizes = about.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)!!.getOutputSizes(MediaCodec::class.java).map { it.width to it.height }
        size = cameraSize(sizes, m.optInt("max", 1280).coerceIn(640, 1920))
        val c = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        val surface = runCatching {
            c.setCallback(Output(), work)
            c.configure(MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, size.first, size.second).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                setInteger(MediaFormat.KEY_BIT_RATE, if (size.first > 1300) 9_000_000 else 5_000_000)
                setInteger(MediaFormat.KEY_FRAME_RATE, 30)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 4)
                setInteger(MediaFormat.KEY_LATENCY, 1)
                setInteger(MediaFormat.KEY_PRIORITY, 0)
                setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
            }, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            c.createInputSurface().also { c.start() }
        }.getOrElse { c.release(); return fail("This phone couldn't encode its camera") }
        codec = c
        announce()
        runCatching { cams.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(d: CameraDevice) { if (codec !== c) return d.close(); device = d; runCatching { run(d, surface, about, m.optDouble("zoom", 1.0).toFloat()) }.onFailure { fail("The phone's camera didn't start") } }
            override fun onDisconnected(d: CameraDevice) { d.close(); if (device === d) fail("Another app took the phone's camera") }
            override fun onError(d: CameraDevice, e: Int) { d.close(); if (codec === c) fail("The phone's camera didn't start") }
        }, work) }.onFailure { fail("The phone's camera didn't start") }
    }

    private fun run(d: CameraDevice, surface: Surface, about: CameraCharacteristics, zoom: Float) {
        @Suppress("DEPRECATION") d.createCaptureSession(listOf(surface), object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(s: CameraCaptureSession) {
                if (device !== d) return
                session = s
                val r = d.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
                    addTarget(surface)
                    set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
                    about.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)?.filter { it.upper == 30 }?.maxByOrNull { -it.lower }?.let { set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, Range(it.lower, it.upper)) }
                    val all = about.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)
                    if (zoom > 1f && all != null) { val w = (all.width() / zoom).toInt(); val h = (all.height() / zoom).toInt(); set(CaptureRequest.SCALER_CROP_REGION, Rect((all.width() - w) / 2, (all.height() - h) / 2, (all.width() + w) / 2, (all.height() + h) / 2)) }
                }.build()
                runCatching { s.setRepeatingRequest(r, null, work) }.onFailure { fail("The phone's camera didn't start") }
                live = true
            }
            override fun onConfigureFailed(s: CameraCaptureSession) = fail("The phone's camera didn't start")
        }, work)
    }

    private inner class Output : MediaCodec.Callback() {
        private var head = ByteString.EMPTY
        override fun onInputBufferAvailable(c: MediaCodec, i: Int) {}
        override fun onOutputFormatChanged(c: MediaCodec, f: MediaFormat) {}
        override fun onError(c: MediaCodec, e: MediaCodec.CodecException) { if (c === codec) fail("The phone's video encoder stopped") }
        override fun onOutputBufferAvailable(c: MediaCodec, i: Int, info: MediaCodec.BufferInfo) {
            if (c !== codec) return
            val buf = c.getOutputBuffer(i) ?: return
            buf.position(info.offset).limit(info.offset + info.size)
            if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0) head = buf.toByteString()
            else if (info.size > 0) {
                val key = info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0
                val queued = OrbitLink.queued()
                if (gate.pass(key, queued)) {
                    val b = Buffer().writeUtf8(MirrorService.HEAD).writeShort(0)
                    if (key) b.write(head)
                    b.write(buf)
                    OrbitLink.sendFrame(b.readByteString())
                } else if (queued < 128 * 1024) c.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) })
            }
            c.releaseOutputBuffer(i, false)
        }
    }

    companion object { @Volatile var self: CameraActivity? = null; private set }
}

@Composable
private fun CameraScreen(front: Boolean, live: Boolean, flip: () -> Unit, stop: () -> Unit) = Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp), modifier = Modifier.padding(24.dp)) {
        Box(Modifier.size(64.dp).clip(CircleShape).background(if (live) Orbit.Indigo else Color(0xFF26282C)), contentAlignment = Alignment.Center) { Icon(Icons.Rounded.Videocam, null, tint = if (live) Orbit.OnAccent else Color.White) }
        Text(if (live) "On ${OrbitLink.laptopName.value.ifEmpty { "your computer" }}" else "Starting the camera…", color = Color.White, style = MaterialTheme.typography.titleLarge)
        Text("The ${if (front) "front" else "back"} camera is your computer's webcam while this page is open. Stand the phone sideways for a wide picture.", color = Color(0xFFA9ACB2),
            style = MaterialTheme.typography.bodyMedium, textAlign = TextAlign.Center)
        Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(18.dp)) {
            for ((icon, label, act) in listOf(Triple(Icons.Rounded.Cameraswitch, "Other camera", flip), Triple(Icons.Rounded.Stop, "Stop", stop)))
                Column(Modifier.clip(androidx.compose.foundation.shape.RoundedCornerShape(16.dp)).clickable(onClickLabel = label, onClick = act).padding(8.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.size(56.dp).clip(CircleShape).background(Color(0xFF26282C)), contentAlignment = Alignment.Center) { Icon(icon, null, tint = Color.White) }
                    Text(label, color = Color.White, style = MaterialTheme.typography.labelMedium)
                }
        }
    }
}

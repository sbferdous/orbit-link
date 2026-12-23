package local.orbit

import android.app.Notification
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Log
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import uniffi.orbit_core.Device
import uniffi.orbit_core.Info
import uniffi.orbit_core.OrbitNode
import uniffi.orbit_core.Platform
import uniffi.orbit_core.startNode
import kotlinx.coroutines.sync.withLock

/**
 * This phone as an equal Orbit device (the Rust core, core/): it pairs with any phone, tablet or computer and
 * talks to each directly, no laptop in between. Other devices' requests are answered by the same code that
 * answers the laptop (PhoneSide.answer); the core has already checked they're allowed.
 */
object Core {
    private const val TAG = "OrbitCore"
    /** What this phone offers others (core/CAPABILITIES.md); their apps show only what's here. */
    private val CAPS = listOf("find.ring", "stats.read", "clipboard.sync", "share.text", "files.receive",
        "files.browse", "photos.browse", "sms.read", "sms.send", "calls.log", "calls.dial", "contacts.read",
        "phone.switches", "media.control", "notify.mirror", "notify.act")

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var app: Context
    @Volatile var node: OrbitNode? = null
        private set
    /** How [node] was started: reachable from other networks too, or not. */
    private var running = false
    /** Done once the core has started (or failed to): links wait for it instead of skipping it. */
    val started = kotlinx.coroutines.CompletableDeferred<Unit>()
    val devices = MutableStateFlow<List<Device>>(emptyList())
    /** Battery of my other phones, by id: (percent, charging). */
    val battery = MutableStateFlow<Map<String, Pair<Int, Boolean>>>(emptyMap())
    /** A question for the owner ("Add … ?", "May … ?"), shown by [CoreQuestion]. */
    val question = MutableStateFlow<Question?>(null)
    /** Debug builds, for tools/e2e.py: answer every question yes. */
    @Volatile var sayYes = false

    class Question(val title: String, val text: String, val yes: String, val no: String) {
        val answer = CompletableFuture<Boolean?>()
    }

    @Synchronized fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        PhoneNotifs.init(app)
        away.value = prefs().getBoolean("away", false)
        scope.launch { open() }
    }

    private fun prefs() = app.getSharedPreferences("orbit", Context.MODE_PRIVATE)

    /** Reach my devices from other networks too: through iroh's public servers, which pass on data they can't read but see
     *  this phone's internet address. Off unless the user turns it on (Settings): then only the home network is used. */
    val away = MutableStateFlow(false)
    private val opening = kotlinx.coroutines.sync.Mutex()

    /** Switches [away]: the core starts again (links to my devices break off and come back by themselves). */
    fun setAway(on: Boolean) {
        if (away.value == on) return
        away.value = on
        prefs().edit().putBoolean("away", on).apply()
        scope.launch { open() }
    }

    /** Starts the core, or starts it again the way [away] says now. */
    private suspend fun open() = opening.withLock {
        val on = away.value
        if (node != null && running == on) return@withLock  // switched back meanwhile
        node?.let { old -> node = null; runCatching { old.stop() } }
        runCatching {
            val tablet = app.resources.configuration.smallestScreenWidthDp >= 600
            val me = Info(name = deviceName(), kind = if (tablet) "tablet" else "phone", os = "android")
            val n = startNode(File(app.filesDir, "core").path, File(app.cacheDir, "inbox").path, me, CAPS, on, Bridge)
            node = n
            running = on
            Log.i(TAG, "id ${n.id()}")
            refresh()
            n.connectAll()
        }.onFailure { Log.e(TAG, "the core didn't start: $it") }
        started.complete(Unit)
    }

    private var multicast: android.net.wifi.WifiManager.MulticastLock? = null

    /** Finding my devices on the same Wi-Fi without internet (mDNS) needs multicast, which keeps Wi-Fi busier:
     *  only while the app is on screen. */
    @Synchronized fun onScreen(on: Boolean) {
        if (!::app.isInitialized) return
        if (on && multicast == null) {
            multicast = runCatching {
                app.getSystemService(android.net.wifi.WifiManager::class.java)?.createMulticastLock("orbit")
                    ?.apply { setReferenceCounted(false); acquire() }
            }.getOrNull()
        } else if (!on) {
            multicast?.let { runCatching { it.release() } }
            multicast = null
        }
    }

    private fun deviceName() = android.provider.Settings.Global.getString(app.contentResolver, "device_name")
        ?.takeIf { it.isNotBlank() } ?: android.os.Build.MODEL

    fun name(id: String) = devices.value.firstOrNull { it.id == id }?.name ?: "Another device"

    private fun refresh() {
        val was = devices.value.filter { it.online }.map { it.id }.toSet()
        devices.value = node?.devices().orEmpty().sortedBy { it.name.lowercase() }
        PhoneNotifs.members(devices.value.map { it.id }.toSet())
        PhoneNotifs.cameOnline(devices.value.filter { it.online }.map { it.id }.toSet() - was)
    }

    /** A new pairing code (as the link a QR code shows), or null while the core is starting. */
    fun pairLink(): String? = node?.pairLink()

    fun join(link: String, done: (Boolean, String) -> Unit) = scope.launch {
        kotlinx.coroutines.withTimeoutOrNull(5_000) { started.await() }  // the app may have just opened
        val n = node ?: return@launch done(false, "Orbit Link is still starting, try again in a moment")
        runCatching { n.join(link) }
            .onSuccess { id -> refresh(); done(true, "Paired with ${name(id)}") }
            .onFailure { done(false, it.message ?: "Couldn't pair") }
    }

    fun remove(id: String) {
        node?.remove(id)
        refresh()
    }

    fun connectAll() = node?.connectAll()

    fun networkChanged() = scope.launch { node?.networkChanged() }

    /** Asks device `id` something; `cb` gets its answer, with a "msg" a person can read when it says no. */
    fun request(id: String, m: JSONObject, cb: (JSONObject) -> Unit) = scope.launch {
        kotlinx.coroutines.withTimeoutOrNull(5_000) { started.await() }  // from a notification's button: may be starting
        val r = runCatching { JSONObject(node!!.request(id, m.toString())) }
            .getOrElse { JSONObject().put("ok", false).put("msg", "${name(id)} isn't reachable right now") }
        if (r.has("error") && !r.has("msg")) r.put("msg", when (r.optString("error")) {
            "not allowed" -> "${name(id)} didn't allow that"
            else -> r.optString("error")
        })
        cb(r)
    }

    /** Battery of every connected phone, for the cards that show it. */
    fun refreshBattery() = devices.value.filter { it.online && "stats.read" in it.caps }.forEach { d ->
        request(d.id, JSONObject().put("t", "phone_stats")) { r ->
            if (r.has("battery")) battery.value = battery.value + (d.id to (r.optInt("battery", -1) to r.optBoolean("charging")))
        }
    }

    /** Files picked on this phone, to device `id`, one after another. */
    fun sendUris(id: String, uris: List<Uri>) = scope.launch { uris.forEach { sendUri(id, it) } }

    suspend fun sendUri(id: String, uri: Uri): Boolean {
        val n = node ?: return false
        var name = uri.lastPathSegment?.substringAfterLast('/') ?: "file"
        if (uri.scheme != "file") app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) name = it.getString(0) ?: name
        }
        val fid = java.util.UUID.randomUUID().toString().take(12)
        val ok = runCatching {
            val pfd = app.contentResolver.openFileDescriptor(uri, "r") ?: error("can't open it")
            val size = pfd.statSize
            check(size >= 0) { "unknown size" }  // shortcut: streams without a size (rare) can't be sent yet
            Transfers.begin(fid, name, size, up = true, folder = "")
            n.sendFd(id, pfd.detachFd(), name, size.toULong(), fid)
        }.onFailure { Log.w(TAG, "send $name: $it") }.isSuccess
        Transfers.finish(fid, ok)
        return ok
    }

    /** A file another device sent: into Download/Orbit, with a notification that opens it. */
    private fun received(from: String, name: String, path: String) {
        val f = File(path)
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.RELATIVE_PATH, "Download/Orbit")
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val uri = runCatching {
            val u = app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)!!
            app.contentResolver.openOutputStream(u)!!.use { out -> f.inputStream().use { it.copyTo(out, 256 * 1024) } }
            app.contentResolver.update(u, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            u
        }.getOrNull()
        f.delete()
        Transfers.finish("$from/$name", uri != null, uri)
        if (uri == null) return
        val open = PendingIntent.getActivity(app, uri.hashCode(),
            Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), PendingIntent.FLAG_IMMUTABLE)
        PhoneSide.notify(uri.hashCode(), Notification.Builder(app, PhoneSide.CH_ALERT).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle("Received from ${name(from)}").setContentText(name).setContentIntent(open).setAutoCancel(true).build())
    }

    /** Puts a question to the owner and waits (on the core's thread) up to 55 s; null: no answer. */
    private fun ask(q: Question): Boolean? {
        if (sayYes) return true
        question.value = q
        // not looking at the app: a notification brings them to the question
        val open = PendingIntent.getActivity(app, 7, app.packageManager.getLaunchIntentForPackage(app.packageName),
            PendingIntent.FLAG_IMMUTABLE)
        PhoneSide.notify(7, Notification.Builder(app, PhoneSide.CH_ALERT).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(q.title).setContentText(q.text).setContentIntent(open).setAutoCancel(true).build())
        val a = runCatching { q.answer.get(55, TimeUnit.SECONDS) }.getOrNull()
        question.compareAndSet(q, null)
        app.getSystemService(android.app.NotificationManager::class.java).cancel(7)
        return a
    }

    /** What "may … ?" asks, in words. */
    private fun what(cap: String) = when (cap) {
        "notify.mirror" -> "show your notifications"
        "notify.act" -> "reply to and clear your notifications"
        "sms.read" -> "read your texts"
        "sms.send" -> "send texts from this phone"
        "calls.log" -> "see your recent calls"
        "calls.dial" -> "start calls on this phone"
        "photos.browse" -> "see your photos"
        "files.browse" -> "browse and copy your files"
        "contacts.read" -> "see your contacts' photos"
        "notify.act" -> "answer and clear your notifications"
        "input.control" -> "tap and type on this phone"
        "screen.view" -> "see this phone's screen"
        "phone.switches" -> "switch the torch, ringer and Do Not Disturb"
        "notes.sync" -> "read and change your notes"
        else -> "use \"$cap\""
    }

    private object Bridge : Platform {
        override fun handle(from: String, request: String): String {
            val m = JSONObject(request).put("from", from).put("from_name", name(from))
            return when (m.optString("t")) {
                "notif_subscribe", "notif_unsubscribe" -> PhoneNotifs.subscribe(from, m.optString("t") == "notif_subscribe")
                // the file goes to whoever asked, straight
                "photo" -> m.optLong("photo").takeIf { it > 0 }?.let { PhoneControls.photoUri(it) }?.let { uri ->
                    scope.launch { sendUri(from, uri) }
                    JSONObject().put("ok", true)
                } ?: JSONObject().put("ok", false).put("msg", "Allow photos in Orbit Link on ${deviceName()}")
                "pull" -> PhoneControls.storageFile(m.optString("path"))?.takeIf { it.isFile }?.let { f ->
                    scope.launch { sendUri(from, Uri.fromFile(f)) }
                    JSONObject().put("ok", true)
                } ?: JSONObject().put("ok", false).put("msg", "That file isn't there")
                else -> PhoneSide.answer(m)
            }.toString()
        }

        override fun event(from: String, event: String) {
            val m = JSONObject(event)
            when (m.optString("t")) {
                "phone" -> if (m.has("battery"))
                    battery.value = battery.value + (from to (m.optInt("battery", -1) to m.optBoolean("charging")))
                "ring_stopped" -> OrbitLink.toast.value = "${name(from)} stopped ringing"
                "notif", "notif_gone", "notifs" -> PhoneNotifs.got(from, m)
            }
        }

        override fun ask(from: String, capability: String) =
            ask(Question("Allow ${name(from)}?", "${name(from)} wants to ${what(capability)}.", "Allow", "Don't allow"))

        override fun confirm(name: String, kind: String) = ask(Question("Add $name?",
            "$name ($kind) scanned this phone's code. Add it to your devices? Only say yes if it's yours.",
            "Add", "Cancel")) == true

        override fun file(from: String, name: String, path: String) = received(from, name, path)

        override fun progress(transfer: String, done: ULong, total: ULong) {
            if (Transfers.list.value.none { it.id == transfer })  // a file arriving: its id is "from/name"
                Transfers.begin(transfer, transfer.substringAfter('/'), total.toLong(), up = false, folder = "")
            Transfers.progress(transfer, done.toLong())
        }

        override fun changed() = refresh()
        override fun tunnel(from: String, tunnel: uniffi.orbit_core.Tunnel) = tunnel.end()  // a phone isn't a computer to use
    }
}

/**
 * The computer link over a core tunnel, dressed as OkHttp's WebSocket: OrbitLink's code stays as it is, and the
 * link works wherever both devices have internet, with no address, port or certificate.
 */
class CoreSocket(private val listener: okhttp3.WebSocketListener) : okhttp3.WebSocket, uniffi.orbit_core.TunnelListener {
    @Volatile var tunnel: uniffi.orbit_core.Tunnel? = null
    override fun request(): okhttp3.Request = okhttp3.Request.Builder().url("https://orbit.invalid/").build()
    override fun queueSize(): Long = tunnel?.queued()?.toLong() ?: 0L
    override fun send(text: String) = tunnel?.sendText(text) ?: false
    override fun send(bytes: okio.ByteString) = tunnel?.sendBytes(bytes.toByteArray()) ?: false
    override fun close(code: Int, reason: String?): Boolean { tunnel?.end(); return true }
    override fun cancel() { tunnel?.end() }

    override fun text(text: String) = deliver { listener.onMessage(this, text) }
    override fun bytes(data: ByteArray) = deliver { listener.onMessage(this, okio.ByteString.of(*data)) }
    override fun closed(failed: Boolean) = deliver {
        if (failed) listener.onFailure(this, java.io.IOException("the link broke"), null) else listener.onClosed(this, 1000, "")
    }

    /** Like OkHttp: a message the app fails on ends the link as broken (so it reconnects). Thrown on, the core's
     *  reader would stop without either side hearing it, and the app would believe in a dead link. */
    private inline fun deliver(f: () -> Unit) = try { f() } catch (e: Exception) {
        android.util.Log.w("OrbitLink", "a message from the computer failed", e)
        tunnel?.end()
        listener.onFailure(this, e, null)
    }
}

package local.orbit

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.RingtoneManager
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.provider.Telephony
import android.service.notification.StatusBarNotification
import android.telephony.SmsManager
import android.telephony.TelephonyManager
import android.util.Base64
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import kotlinx.coroutines.launch
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.util.concurrent.ConcurrentHashMap

/** Everything the laptop learns from or asks of the phone: what KDE Connect used to do. */
object PhoneSide {
    const val CH_LINK = "link"
    const val CH_ALERT = "alerts"
    const val CH_RING = "ring"
    private lateinit var app: Context
    private val main = Handler(Looper.getMainLooper())
    /** Pictures are scaled and compressed here: on the main thread the app's screens stuttered at every change. */
    private val worker by lazy { Handler(android.os.HandlerThread("phone-side").apply { start() }.looper) }

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        PhoneControls.init(app)
        Clock.init(app)
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_LINK, "Connection", NotificationManager.IMPORTANCE_MIN))
        nm.createNotificationChannel(NotificationChannel(CH_ALERT, "From the computer", NotificationManager.IMPORTANCE_DEFAULT))
        nm.createNotificationChannel(NotificationChannel(CH_RING, "Find my phone", NotificationManager.IMPORTANCE_HIGH))
    }

    fun granted(p: String) = ContextCompat.checkSelfPermission(app, p) == PackageManager.PERMISSION_GRANTED

    fun onConnected() {
        worker.post {  // not on the link's reader thread: icons and pictures would hold up what the computer sends
            lastPhone = ""
            lastMedia = ""
            sentArt = ""
            sentIcons.clear()
            // here a failure would be a crash, where on the link's thread it wasn't
            runCatching { sendPhone(); sendNotifs(); sendMedia() }.onFailure { android.util.Log.w("OrbitLink", "first news", it) }
        }
    }

    // ---------------- battery and network ----------------
    private var lastPhone = ""

    fun pushPhone() { if (::app.isInitialized) worker.post { sendPhone() } }

    private fun sendPhone() {
        val b = app.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = b?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = b?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = b?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val tm = app.getSystemService(TelephonyManager::class.java)
        val net = if (granted(Manifest.permission.READ_PHONE_STATE)) runCatching { netName(tm.dataNetworkType) }
            .getOrDefault("") else ""
        val signal = runCatching { tm.signalStrength?.level ?: -1 }.getOrDefault(-1)
        val cm = app.getSystemService(ConnectivityManager::class.java)
        val wifi = cm.getNetworkCapabilities(cm.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        val m = JSONObject().put("t", "phone").put("battery", if (level >= 0) level * 100 / scale else -1)
            .put("charging", status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL)
            .put("net", net).put("signal", signal).put("wifi", if (wifi) "Wi-Fi" else "")
            .put("maker", Build.MANUFACTURER).put("model", Build.MODEL)  // so the computer draws this phone's design
        val s = m.toString()
        if (s != lastPhone && OrbitLink.online) { lastPhone = s; OrbitLink.send(m) }
    }

    private fun netName(t: Int) = when (t) {
        TelephonyManager.NETWORK_TYPE_NR -> "5G"
        TelephonyManager.NETWORK_TYPE_LTE -> "LTE"
        TelephonyManager.NETWORK_TYPE_HSPAP, TelephonyManager.NETWORK_TYPE_HSPA, TelephonyManager.NETWORK_TYPE_HSDPA,
        TelephonyManager.NETWORK_TYPE_HSUPA, TelephonyManager.NETWORK_TYPE_UMTS -> "3G"
        TelephonyManager.NETWORK_TYPE_EDGE, TelephonyManager.NETWORK_TYPE_GPRS -> "2G"
        TelephonyManager.NETWORK_TYPE_UNKNOWN -> ""
        else -> "Mobile"
    }

    // ---------------- notifications ----------------
    @Volatile var listener: NotifListener? = null
    private val active = ConcurrentHashMap<String, StatusBarNotification>()
    private val sentIcons: MutableSet<String> = ConcurrentHashMap.newKeySet()

    fun listenerEnabled() = ::app.isInitialized &&
        androidx.core.app.NotificationManagerCompat.getEnabledListenerPackages(app).contains(app.packageName)

    /** Worth showing on the laptop: not ours, not a group summary, not a silent ongoing one (music, downloads). */
    private fun worth(sbn: StatusBarNotification): Boolean {
        val n = sbn.notification
        if (sbn.packageName == app.packageName) return false
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return false
        if (sbn.isOngoing) return false
        val e = n.extras
        return !e.getCharSequence(Notification.EXTRA_TITLE).isNullOrBlank() || !e.getCharSequence(Notification.EXTRA_TEXT).isNullOrBlank()
    }

    private fun describe(sbn: StatusBarNotification): JSONObject {
        val n = sbn.notification
        val e = n.extras
        val pm = app.packageManager
        val label = runCatching { pm.getApplicationLabel(pm.getApplicationInfo(sbn.packageName, 0)).toString() }
            .getOrDefault(sbn.packageName)
        val text = (e.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: e.getCharSequence(Notification.EXTRA_TEXT))?.toString() ?: ""
        val actions = n.actions.orEmpty()
        return JSONObject().put("key", sbn.key).put("pkg", sbn.packageName).put("app", label)
            .put("title", e.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: "")
            .put("text", text).put("time", sbn.postTime)
            .put("reply", actions.any { a -> a.remoteInputs?.isNotEmpty() == true })
            .put("actions", JSONArray(actions.filter { it.remoteInputs.isNullOrEmpty() }.map { it.title.toString() }.take(3)))
            .put("clearable", sbn.isClearable)
    }

    private fun sendIcon(pkg: String, size: Int = 64, again: Boolean = false) {
        if (!sentIcons.add(pkg) && !again) return
        val d = runCatching { app.packageManager.getApplicationIcon(pkg) }.getOrNull() ?: return
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        d.setBounds(0, 0, size, size)
        d.draw(Canvas(bmp))
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.PNG, 100, out)
        OrbitLink.send(JSONObject().put("t", "appicon").put("pkg", pkg).put("png", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)))
    }

    fun posted(sbn: StatusBarNotification) { worker.post { tellPosted(sbn) } }

    private fun tellPosted(sbn: StatusBarNotification) {
        if (!worth(sbn)) return
        active[sbn.key] = sbn
        val m = describe(sbn).put("t", "notif")
        PhoneNotifs.tell(m)  // my other phones and tablets that asked
        if (!OrbitLink.online) return
        sendIcon(sbn.packageName)
        OrbitLink.send(m)
    }

    // the same thread as posted, so a notification gone at once isn't announced after its removal
    fun removed(sbn: StatusBarNotification) { worker.post { tellRemoved(sbn) } }

    private fun tellRemoved(sbn: StatusBarNotification) {
        if (active.remove(sbn.key) == null) return
        val m = JSONObject().put("t", "notif_gone").put("key", sbn.key)
        PhoneNotifs.tell(m)
        if (OrbitLink.online) OrbitLink.send(m)
    }

    /** The notifications showing now, oldest first (and `active` refreshed to match). */
    fun notifList(): JSONArray {
        val items = JSONArray()
        val l = listener ?: return items
        active.clear()
        runCatching { l.activeNotifications }.getOrNull().orEmpty().filter(::worth).sortedBy { it.postTime }.forEach {
            active[it.key] = it
            items.put(describe(it))
        }
        return items
    }

    fun pushAllNotifs() { worker.post { sendNotifs() } }

    private fun sendNotifs() {
        if (listener == null) return
        val items = notifList()
        active.values.map { it.packageName }.toSet().forEach { sendIcon(it) }
        OrbitLink.send(JSONObject().put("t", "notifs").put("items", items))
    }

    fun dismiss(key: String) { listener?.cancelNotification(key) }

    fun reply(key: String, text: String): Boolean {
        val sbn = active[key] ?: return false
        val action = sbn.notification.actions?.firstOrNull { !it.remoteInputs.isNullOrEmpty() } ?: return false
        val intent = Intent()
        val results = Bundle()
        action.remoteInputs.forEach { results.putCharSequence(it.resultKey, text) }
        RemoteInput.addResultsToIntent(action.remoteInputs, intent, results)
        return runCatching { action.actionIntent.send(app, 0, intent) }.isSuccess
    }

    private fun runAction(key: String, index: Int): Boolean {
        val sbn = active[key] ?: return false
        val a = sbn.notification.actions?.filter { it.remoteInputs.isNullOrEmpty() }?.getOrNull(index) ?: return false
        return runCatching { a.actionIntent.send() }.isSuccess
    }

    // ---------------- media ----------------
    @Volatile private var controller: MediaController? = null
    private val mediaCallback = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) = pushMedia()
        override fun onMetadataChanged(metadata: MediaMetadata?) = pushMedia()
    }

    fun watchMedia() {
        val msm = app.getSystemService(MediaSessionManager::class.java)
        val comp = ComponentName(app, NotifListener::class.java)
        runCatching {
            msm.addOnActiveSessionsChangedListener({ list -> pickController(list) }, comp, worker)
            worker.post { runCatching { pickController(msm.getActiveSessions(comp)) } }
        }
    }

    private fun pickController(list: List<MediaController>?) {
        val c = list?.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING } ?: list?.firstOrNull()
        if (c?.sessionToken == controller?.sessionToken) return
        controller?.unregisterCallback(mediaCallback)
        controller = c
        c?.registerCallback(mediaCallback, worker)
        pushMedia()
    }

    private var sentArt = ""
    private var lastMedia = ""
    private var lastPos = 0L
    private var lastPosAt = 0L
    private val mediaNow = Runnable { sendMedia() }

    /** Players report a change several times over: one push, a moment later, with how things ended up. */
    fun pushMedia() { worker.removeCallbacks(mediaNow); worker.postDelayed(mediaNow, 60) }

    private fun sendMedia() {
        if (!OrbitLink.online) return
        val c = controller
        val md = c?.metadata
        if (c == null || md == null) {
            lastMedia = ""
            OrbitLink.send(JSONObject().put("t", "media").put("none", true)); return
        }
        val pm = app.packageManager
        val label = runCatching { pm.getApplicationLabel(pm.getApplicationInfo(c.packageName, 0)).toString() }.getOrDefault("")
        val ps = c.playbackState
        val playing = ps?.state == PlaybackState.STATE_PLAYING
        // position now, not at the player's last update; the laptop counts on from here
        val pos = ps?.let {
            it.position + if (playing) ((android.os.SystemClock.elapsedRealtime() - it.lastPositionUpdateTime) * it.playbackSpeed).toLong() else 0
        } ?: 0L
        val m = JSONObject().put("t", "media")
            .put("title", md.getString(MediaMetadata.METADATA_KEY_TITLE) ?: "")
            .put("artist", md.getString(MediaMetadata.METADATA_KEY_ARTIST) ?: md.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST) ?: "")
            .put("album", md.getString(MediaMetadata.METADATA_KEY_ALBUM) ?: "")  // finds the right lyrics
            .put("playing", playing).put("pos", pos).put("dur", md.getLong(MediaMetadata.METADATA_KEY_DURATION))
            .put("app", label).put("vol", PhoneControls.mediaVolume())
            .put("seek", (ps?.actions ?: 0L) and PlaybackState.ACTION_SEEK_TO != 0L)
        val art = md.getBitmap(MediaMetadata.METADATA_KEY_ART) ?: md.getBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART)
            ?: md.getBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON)
        var cover = ""  // goes along only when it changed
        if (art != null) {
            val k = minOf(1f, 320f / maxOf(art.width, art.height))
            val small = Bitmap.createScaledBitmap(art, maxOf(1, (art.width * k).toInt()), maxOf(1, (art.height * k).toInt()), true)
            val out = ByteArrayOutputStream()
            small.compress(Bitmap.CompressFormat.JPEG, 85, out)
            val bytes = out.toByteArray()
            val id = java.security.MessageDigest.getInstance("SHA-1").digest(bytes).take(8).joinToString("") { "%02x".format(it) }
            m.put("art_id", id)
            if (id != sentArt) { cover = Base64.encodeToString(bytes, Base64.NO_WRAP); sentArt = id }
        }
        // the computer counts the position on by itself: say nothing while only that moved, as expected
        val now = android.os.SystemClock.elapsedRealtime()
        val same = JSONObject(m.toString()).apply { remove("pos") }.toString()
        val expected = lastPos + if (playing) now - lastPosAt else 0L
        if (cover.isEmpty() && same == lastMedia && kotlin.math.abs(pos - expected) < 1500) return
        lastMedia = same
        lastPos = pos
        lastPosAt = now
        if (cover.isNotEmpty()) m.put("art", cover)
        OrbitLink.send(m)
    }

    private fun seek(ms: Long): Boolean {
        val t = controller?.transportControls ?: return false
        t.seekTo(ms.coerceAtLeast(0))
        return true
    }

    private fun media(a: String): Boolean {
        val t = controller?.transportControls ?: return false
        when (a) {
            "PlayPause" -> if (controller?.playbackState?.state == PlaybackState.STATE_PLAYING) t.pause() else t.play()
            "Next" -> t.skipToNext()
            "Previous" -> t.skipToPrevious()
            else -> return false
        }
        return true
    }

    // ---------------- SMS ----------------
    private val names = ConcurrentHashMap<String, String>()  // requests are answered side by side

    private fun contactName(address: String): String {
        if (address.isBlank() || !granted(Manifest.permission.READ_CONTACTS)) return ""
        return names.getOrPut(address) {
            runCatching {
                app.contentResolver.query(
                    Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(address)),
                    arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME), null, null, null,
                )?.use { if (it.moveToFirst()) it.getString(0) else "" } ?: ""
            }.getOrDefault("")
        }
    }

    private fun threads(): JSONObject {
        if (!granted(Manifest.permission.READ_SMS)) return JSONObject().put("ok", false).put("msg", "Allow SMS in Orbit Link on the phone")
        val seen = LinkedHashMap<Long, JSONObject>()
        app.contentResolver.query(
            Telephony.Sms.CONTENT_URI, arrayOf("thread_id", "address", "body", "date", "read", "type"),
            null, null, "date DESC",
        )?.use { c ->
            var rows = 0
            while (c.moveToNext() && rows++ < 5000 && seen.size < 80) {
                val tid = c.getLong(0)
                val t = seen[tid]
                if (t == null) {
                    val addr = c.getString(1) ?: ""
                    seen[tid] = JSONObject().put("thread", tid).put("address", addr).put("name", contactName(addr))
                        .put("snippet", c.getString(2) ?: "").put("date", c.getLong(3)).put("out", c.getInt(5) == 2)
                        .put("unread", if (c.getInt(4) == 0) 1 else 0)
                } else if (c.getInt(4) == 0) t.put("unread", t.optInt("unread") + 1)
            }
        }
        return JSONObject().put("ok", true).put("threads", JSONArray(seen.values))
    }

    private fun thread(id: Long): JSONObject {
        if (!granted(Manifest.permission.READ_SMS)) return JSONObject().put("ok", false).put("msg", "Allow SMS in Orbit Link on the phone")
        val msgs = ArrayList<JSONObject>()
        app.contentResolver.query(
            Telephony.Sms.CONTENT_URI, arrayOf("address", "body", "date", "type"), "thread_id = ?", arrayOf(id.toString()),
            "date DESC LIMIT 200",
        )?.use { c ->
            while (c.moveToNext()) msgs += JSONObject().put("address", c.getString(0) ?: "").put("body", c.getString(1) ?: "")
                .put("date", c.getLong(2)).put("out", c.getInt(3) == 2)
        }
        return JSONObject().put("ok", true).put("thread", id).put("messages", JSONArray(msgs.reversed()))
    }

    private fun sendSms(address: String, text: String): JSONObject {
        if (!granted(Manifest.permission.SEND_SMS)) return JSONObject().put("ok", false).put("msg", "Allow SMS in Orbit Link on the phone")
        if (address.isBlank() || text.isBlank()) return JSONObject().put("ok", false).put("msg", "Empty message")
        val sms = app.getSystemService(SmsManager::class.java)
        val parts = sms.divideMessage(text)
        sms.sendMultipartTextMessage(address, null, parts, null, null)
        return JSONObject().put("ok", true)
    }

    // ---------------- find my phone ----------------
    private var ringtone: android.media.Ringtone? = null
    private var savedVolume = -1
    private var tts: android.speech.tts.TextToSpeech? = null
    private var ringStep: Runnable? = null

    /**
     * Find my phone: ring on the alarm channel (it gets through silent mode), from quiet to full over 10 s,
     * with the torch flashing, vibration, and a voice saying where it is. Stops by touch, from the laptop,
     * or by itself after 45 s.
     */
    private fun ring() {
        stopRing(tell = false)
        val am = app.getSystemService(AudioManager::class.java)
        savedVolume = am.getStreamVolume(AudioManager.STREAM_ALARM)
        am.setStreamVolume(AudioManager.STREAM_ALARM, am.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
        val alarm = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build()
        val uri = RingtoneManager.getActualDefaultRingtoneUri(app, RingtoneManager.TYPE_RINGTONE)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
        ringtone = RingtoneManager.getRingtone(app, uri)?.apply {
            audioAttributes = alarm
            isLooping = true
            volume = .15f
            play()
        }
        app.getSystemService(android.os.Vibrator::class.java)?.vibrate(
            android.os.VibrationEffect.createWaveform(longArrayOf(0, 600, 400), 0), alarm)
        tts = android.speech.tts.TextToSpeech(app) { ok ->
            if (ok == android.speech.tts.TextToSpeech.SUCCESS) tts?.setAudioAttributes(alarm)
        }
        val start = android.os.SystemClock.uptimeMillis()
        var n = 0
        ringStep = object : Runnable {
            override fun run() {
                val t = android.os.SystemClock.uptimeMillis() - start
                ringtone?.volume = (.15f + .85f * t / 10_000f).coerceAtMost(1f)
                PhoneControls.torch(n % 2 == 0)  // flash: 250 ms on, 250 ms off
                if (n % 28 == 12) tts?.speak("I'm here!", android.speech.tts.TextToSpeech.QUEUE_FLUSH, null, "find")
                n++
                if (t < 45_000) main.postDelayed(this, 250) else stopRing()
            }
        }.also { main.post(it) }
        val stop = PendingIntent.getService(app, 1, Intent(app, LinkService::class.java).setAction(LinkService.STOP_RING),
            PendingIntent.FLAG_IMMUTABLE)
        notify(7, Notification.Builder(app, CH_RING).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle("Your computer is looking for this phone").setContentText("Tap to stop ringing")
            .setContentIntent(stop).setDeleteIntent(stop).setOngoing(true).build())
    }

    /** tell: let the laptop know, so its Find button stops showing "Stop" (not when the laptop asked). */
    fun stopRing(tell: Boolean = true) {
        val was = ringStep != null || ringtone != null  // a phone with no ringtone still vibrates and flashes
        ringStep?.let { main.removeCallbacks(it) }
        ringStep = null
        ringtone?.stop()
        ringtone = null
        tts?.shutdown()
        tts = null
        if (was) {
            app.getSystemService(android.os.Vibrator::class.java)?.cancel()
            PhoneControls.torch(false)
        }
        if (savedVolume >= 0) {
            app.getSystemService(AudioManager::class.java).setStreamVolume(AudioManager.STREAM_ALARM, savedVolume, 0)
            savedVolume = -1
        }
        app.getSystemService(NotificationManager::class.java).cancel(7)
        if (was && tell) OrbitLink.send(JSONObject().put("t", "ring_stopped"))
    }

    // ---------------- clipboard ----------------
    private var lastClip = ""

    /** Android only lets the app on screen read the clipboard, so this runs when Orbit gains focus. */
    fun offerClipboard() {
        if (!OrbitLink.online) return
        val text = runCatching {
            app.getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(app)?.toString()
        }.getOrNull() ?: return
        if (text.isBlank() || text == lastClip) return
        sendClip(text)
    }

    /** Sends even what was sent before (the Quick Settings tile: a tap means now), and remembers it, so the next
     *  time the app opens it doesn't send older text over something newer. */
    fun sendClip(text: String) {
        lastClip = text
        OrbitLink.send(JSONObject().put("t", "clip").put("text", text.take(100_000)))
    }

    private fun setClip(text: String) {
        lastClip = text
        main.post { app.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("From the computer", text)) }
    }

    // ---------------- files ----------------
    private class Incoming(val uri: Uri, val out: OutputStream, val name: String, val size: Long, val quiet: Boolean,
                           val from: String = "laptop", var got: Long = 0)

    private val incoming = HashMap<String, Incoming>()

    fun fileEvent(m: JSONObject) {
        val fid = m.optString("fid")
        when (m.optString("t")) {
            "file_begin" -> {
                val name = m.optString("name").substringAfterLast('/').trimStart('.').take(180).ifEmpty { "file" }
                val dir = cleanDir(m.optString("dir"))
                if (name.endsWith(".apk") && dir.isEmpty() && !m.has("from")) dropOldCopies(name)
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.RELATIVE_PATH, "Download/Orbit" + if (dir.isEmpty()) "" else "/$dir")
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return
                val out = app.contentResolver.openOutputStream(uri) ?: return
                incoming[fid] = Incoming(uri, out, name, m.optLong("size"), dir.isNotEmpty() || m.optBoolean("quiet"),
                    m.optString("from_name").ifEmpty { "laptop" })
                Transfers.begin(fid, name, m.optLong("size"), up = false, folder = dir)
            }
            "file_chunk" -> chunk(fid, Base64.decode(m.optString("data"), Base64.DEFAULT))
            "file_end" -> incoming.remove(fid)?.let { f ->
                f.out.close()
                app.contentResolver.update(f.uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
                Transfers.finish(fid, true, f.uri)
                if (f.quiet) return  // part of a folder: the Files tab shows it, no notification per file
                val open = PendingIntent.getActivity(app, f.uri.hashCode(),
                    Intent(Intent.ACTION_VIEW, f.uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), PendingIntent.FLAG_IMMUTABLE)
                notify(f.uri.hashCode(), Notification.Builder(app, CH_ALERT).setSmallIcon(R.drawable.ic_stat_orbit)
                    .setContentTitle("Received from ${f.from}").setContentText(f.name).setContentIntent(open).setAutoCancel(true).build())
            }
        }
    }

    /** File bytes, from a binary frame (12-byte id first) or an old-style base64 chunk. */
    /** A file from another phone: at most 4 GB, and 4 at a time. */
    fun peerFileOk(m: JSONObject) = m.optLong("size", -1) in 0..4L * 1024 * 1024 * 1024 &&
        incoming.values.count { it.from != "laptop" } < 4

    fun chunk(fid: String, data: ByteArray, off: Int = 0) {
        val f = incoming[fid] ?: return
        val n = data.size - off
        f.got += n
        if (f.got > f.size) { drop(fid); return }
        if (runCatching { f.out.write(data, off, n) }.isFailure) { drop(fid); return }  // full storage
        Transfers.progress(fid, f.got)
    }

    /** A folder path from the laptop, safe for MediaStore: no "..", no hidden parts, not too deep. */
    fun cleanDir(d: String) = d.replace('\\', '/').split('/').map { it.trim().trimStart('.') }
        .filter { it.isNotEmpty() }.take(16).joinToString("/") { it.take(120) }

    private fun drop(fid: String) = incoming.remove(fid)?.let { f ->
        runCatching { f.out.close() }
        app.contentResolver.delete(f.uri, null, null)
        Transfers.finish(fid, false)
    }

    fun dropAllIncoming() = incoming.keys.toList().forEach(::drop)

    /** Phone -> laptop, chunked so a large video never sits in memory. `dir` keeps a folder's shape on the
     *  laptop; `to` is a laptop folder picked in the Files tab (else Downloads/Orbit). */
    /** One file to the laptop, or (`peer`) through it to another phone. */
    suspend fun sendFile(uri: Uri, dir: String = "", to: String = "", known: Pair<String, Long>? = null, peer: String = "",
                         backup: Boolean = false, fid: String = java.util.UUID.randomUUID().toString().replace("-", "").take(12)): Boolean {
        var name = uri.lastPathSegment?.takeIf { uri.scheme == "file" } ?: "file"
        var size = if (uri.scheme == "file") java.io.File(uri.path!!).length() else -1L
        if (known != null) { name = known.first; size = known.second }
        else if (uri.scheme != "file") app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
            if (it.moveToFirst()) { name = it.getString(0) ?: name; size = if (it.isNull(1)) -1L else it.getLong(1) }
        }
        if (!backup) Transfers.begin(fid, name, size, up = true, folder = dir)  // a backup shows one line of its own
        val ok = runCatching { sendBytes(uri, fid, name, size, dir, to, peer, backup) }.getOrDefault(false)
        if (!backup) Transfers.finish(fid, ok)
        return ok
    }

    private suspend fun sendBytes(uri: Uri, fid: String, name: String, size: Long, dir: String, to: String, peer: String,
                                  backup: Boolean): Boolean {
        val input = app.contentResolver.openInputStream(uri) ?: return false
        fun JSONObject.toPeer() = if (peer.isEmpty()) this else put("peer", peer)
        input.use { s ->
            if (!OrbitLink.sendQueued(JSONObject().put("t", "file_begin").put("fid", fid).put("name", name)
                    .put("size", if (size < 0) Long.MAX_VALUE else size).put("dir", dir).put("to", to)
                    .apply { if (backup) put("backup", true) }.toPeer())) return false
            val head = fid.toByteArray()
            val buf = ByteArray(256 * 1024)
            var sent = 0L
            while (true) {
                val n = s.read(buf)
                if (n <= 0) break
                val ok = if (OrbitLink.laptopBin) OrbitLink.sendBytes(head, buf, n)  // raw bytes: no base64, no JSON
                else OrbitLink.sendQueued(JSONObject().put("t", "file_chunk").put("fid", fid)
                    .put("data", Base64.encodeToString(buf, 0, n, Base64.NO_WRAP)).toPeer())
                if (!ok) return false
                sent += n
                if (!backup) Transfers.progress(fid, sent)
            }
            return OrbitLink.sendQueued(JSONObject().put("t", "file_end").put("fid", fid).toPeer())
        }
    }

    // ---------------- the laptop asks ----------------
    fun answer(m: JSONObject): JSONObject = runCatching {
        when (m.optString("t")) {
            "sms_threads" -> threads()
            "sms_thread" -> thread(m.optLong("thread"))
            "sms_send" -> sendSms(m.optString("address"), m.optString("text"))
            "ring" -> { main.post { ring() }; JSONObject().put("ok", true) }  // TTS and the flash timer live on main
            "ring_stop" -> { main.post { stopRing(tell = false) }; JSONObject().put("ok", true) }
            "notif_reply" -> JSONObject().put("ok", reply(m.optString("key"), m.optString("text")))
            "notif_dismiss" -> {
                val key = m.optString("key")
                listener?.cancelNotification(key)
                JSONObject().put("ok", listener != null)
            }
            "notif_action" -> JSONObject().put("ok", runAction(m.optString("key"), m.optInt("index")))
            "media_ctl" -> JSONObject().put("ok", media(m.optString("a"))).also {
                // the window already shows the change: tell it again what is true, in case the player ignored it
                worker.postDelayed({ lastMedia = ""; runCatching { sendMedia() } }, 500)
            }
            "clip_set" -> { setClip(m.optString("text")); JSONObject().put("ok", true) }
            "phone_stats" -> PhoneControls.stats()
            "ringer" -> PhoneControls.ringer(m.optString("mode"))
            "dnd" -> PhoneControls.dnd(m.optBoolean("on"))
            "torch" -> PhoneControls.torch(m.optBoolean("on"))
            "media_vol" -> PhoneControls.mediaVol(m.optInt("v")).also { main.postDelayed({ pushMedia() }, 200) }
            "media_seek" -> JSONObject().put("ok", seek(m.optLong("ms")))
            "hotspot" -> PhoneControls.hotspotPrompt()
            "adb_wifi" -> PhoneControls.adbWifi()
            "mirror" -> Mirror.request(app, m)
            "camera" -> Webcam.request(app, m)
            "gallery" -> PhoneControls.gallery(m.optInt("n", 12), m.optInt("offset").coerceAtLeast(0), m.optString("album"))
            "albums" -> PhoneControls.albums()
            "contact_photos" -> PhoneControls.contactPhotos(m.optJSONArray("numbers"))
            "app_icons" -> {
                val pkgs = m.optJSONArray("pkgs")
                for (i in 0 until minOf(pkgs?.length() ?: 0, 500)) sendIcon(pkgs!!.getString(i), 128, again = true)
                JSONObject().put("ok", true)
            }
            "photo" -> m.optLong("photo").takeIf { it > 0 }?.let { PhoneControls.photoUri(it) }?.let { uri ->
                kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch { runCatching { sendFile(uri) } }
                JSONObject().put("ok", true)
            } ?: JSONObject().put("ok", false).put("msg", "Allow photos in Orbit Link on the phone")
            "files" -> PhoneControls.files(m.optString("path"))
            "pull" -> PhoneControls.storageFile(m.optString("path"))?.takeIf { it.isFile }?.let { f ->
                kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch { runCatching { sendFile(Uri.fromFile(f)) } }
                JSONObject().put("ok", true)
            } ?: JSONObject().put("ok", false).put("msg", "That file isn't there")
            "share_text" -> Peers.received(m.optString("from_name").ifEmpty { "Another phone" }, m.optString("text"))
            "calls" -> PhoneControls.calls(m.optInt("n", 8))
            "call" -> PhoneControls.call(m.optString("number"))
            "stream_vol" -> PhoneControls.streamVol(m.optString("stream"), m.optInt("v"))
            "storage_detail" -> PhoneControls.storageDetail()
            "storage_settings" -> PhoneControls.show(Intent(android.provider.Settings.ACTION_INTERNAL_STORAGE_SETTINGS),
                "Free up space", "Tap to see what fills the phone", "Free up space on the phone")
            "cleanup" -> PhoneControls.cleanup()
            "cleanup_free" -> PhoneControls.cleanupFree(m.optString("what"), m.optJSONArray("ids"))
            "saver" -> PhoneControls.saver(m.optBoolean("on"))
            "wifi_scan" -> PhoneControls.wifiScan()
            "wifi_allow" -> PhoneControls.show(Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", app.packageName, null)), "Allow Location for Orbit Link", "Tap Permissions, then Location",
                "Allow Location on the phone")
            "wifi_pick" -> m.optString("ssid").take(64).ifBlank { "a network" }.let { s ->  // Android lets only the user switch networks
                PhoneControls.show(Intent(android.provider.Settings.Panel.ACTION_WIFI), "Pick a Wi-Fi network", "Tap, then choose $s",
                    "Tap $s on the phone")
            }
            "net_panel" -> PhoneControls.show(Intent(android.provider.Settings.Panel.ACTION_INTERNET_CONNECTIVITY),
                "Mobile data", "Tap to switch it", "Switch it on the phone")
            "timer" -> Clock.timer(m.optInt("secs"), m.optString("label"))
            "alarm" -> Clock.alarm(m.optInt("hour", -1), m.optInt("minute", -1), m.optString("label"))
            "backup" -> {  // the computer's switch; without "on" it only asks
                if (m.has("on") && m.optBoolean("on") && !PhoneSide.granted(PhoneControls.PHOTOS))
                    JSONObject().put("ok", false).put("msg", "Allow photos and videos for Orbit Link on the phone first")
                else {
                    if (m.has("on")) PhotoBackup.set(m.optBoolean("on"))
                    JSONObject().put("ok", true).put("on", PhotoBackup.wanted()).put("note", PhotoBackup.status.value)
                }
            }
            else -> JSONObject().put("ok", false).put("msg", "Unknown request")
        }
    }.getOrElse { JSONObject().put("ok", false).put("msg", it.message ?: "Failed on the phone") }

    /** A newer build of the same app replaces the old copies ("Orbit.apk", "Orbit (3).apk"...), so the one
     *  in Downloads is always the one to install. Only files Orbit itself saved can be removed. */
    private fun dropOldCopies(name: String) {
        val stem = Regex.escape(name.removeSuffix(".apk"))
        val same = Regex("$stem( \\(\\d+\\))?\\.apk")
        runCatching {
            app.contentResolver.query(MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                arrayOf(MediaStore.Downloads._ID, MediaStore.Downloads.DISPLAY_NAME),
                "${MediaStore.Downloads.RELATIVE_PATH} LIKE ?", arrayOf("Download/Orbit%"), null)?.use { c ->
                while (c.moveToNext()) if (same.matches(c.getString(1) ?: "")) runCatching {
                    app.contentResolver.delete(android.content.ContentUris.withAppendedId(MediaStore.Downloads.EXTERNAL_CONTENT_URI, c.getLong(0)), null, null)
                }
            }
        }
    }

    fun alert(title: String, text: String) = notify(title.hashCode(), Notification.Builder(app, CH_ALERT)
        .setSmallIcon(R.drawable.ic_stat_orbit).setContentTitle(title).setContentText(text).setAutoCancel(true).build())

    fun notify(id: Int, n: Notification) {
        if (android.os.Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS)) return
        app.getSystemService(NotificationManager::class.java).notify(id, n)
    }
}

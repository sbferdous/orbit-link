package local.orbit

import android.app.ActivityManager
import android.app.ActivityOptions
import android.app.DownloadManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.WallpaperManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.camera2.CameraManager
import android.location.LocationManager
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.TrafficStats
import android.net.wifi.WifiManager
import android.os.Build
import android.os.BatteryManager
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.StatFs
import android.os.SystemClock
import android.provider.Settings
import android.content.ContentUris
import android.net.Uri
import android.os.Bundle
import android.provider.CallLog
import android.provider.MediaStore
import android.telecom.TelecomManager
import android.util.Base64
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs

/** The phone's cards on the laptop: the numbers they show and the switches they flip. Read only when asked. */
object PhoneControls {
    private lateinit var app: Context
    private val main = Handler(Looper.getMainLooper())
    private var torchOn = false
    private var torchId: String? = null
    private var lastRx = -1L
    private var lastTx = -1L
    private var lastAt = 0L

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        runCatching {
            val cm = app.getSystemService(CameraManager::class.java)
            torchId = cm.cameraIdList.firstOrNull { id ->
                cm.getCameraCharacteristics(id).get(android.hardware.camera2.CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            }
            cm.registerTorchCallback(object : CameraManager.TorchCallback() {
                override fun onTorchModeChanged(cameraId: String, enabled: Boolean) {
                    if (cameraId == torchId) torchOn = enabled
                }
            }, main)
        }
        runCatching {
            @Suppress("DEPRECATION") app.registerReceiver(object : android.content.BroadcastReceiver() {
                override fun onReceive(c: Context, i: Intent) = OrbitLink.wallpaperChanged()
            }, IntentFilter(Intent.ACTION_WALLPAPER_CHANGED))
        }
        // a new wallpaper changes its colours: send the picture to the laptop then, and only then
        runCatching {
            WallpaperManager.getInstance(app).addOnColorsChangedListener({ _, which ->
                if (which and WallpaperManager.FLAG_SYSTEM != 0 || which and WallpaperManager.FLAG_LOCK != 0) OrbitLink.wallpaperChanged()
            }, main)
        }
    }

    private fun health(h: Int) = when (h) {
        BatteryManager.BATTERY_HEALTH_GOOD -> "good"
        BatteryManager.BATTERY_HEALTH_OVERHEAT -> "overheating"
        BatteryManager.BATTERY_HEALTH_DEAD -> "worn out"
        BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE -> "over voltage"
        BatteryManager.BATTERY_HEALTH_COLD -> "cold"
        else -> ""
    }

    fun stats(): JSONObject {
        val b = app.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val bm = app.getSystemService(BatteryManager::class.java)
        val level = b?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = b?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = b?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val mv = b?.getIntExtra(BatteryManager.EXTRA_VOLTAGE, 0) ?: 0
        var cur = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW).toLong()
        if (cur == Long.MIN_VALUE || cur == Int.MIN_VALUE.toLong()) cur = 0
        if (abs(cur) in 1..9_999) cur *= 1000 // some phones report mA instead of µA
        val watts = abs(cur) / 1e6 * mv / 1e3
        val cycles = b?.getIntExtra("android.os.extra.CYCLE_COUNT", -1) ?: -1

        val st = StatFs(Environment.getDataDirectory().path)
        val mi = ActivityManager.MemoryInfo().also { app.getSystemService(ActivityManager::class.java).getMemoryInfo(it) }

        val cm = app.getSystemService(ConnectivityManager::class.java)
        val caps = cm.getNetworkCapabilities(cm.activeNetwork)
        val wifi = caps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        val rx = TrafficStats.getTotalRxBytes()
        val tx = TrafficStats.getTotalTxBytes()
        val now = SystemClock.elapsedRealtime()
        val dt = (now - lastAt) / 1000.0
        val rxRate = if (lastRx >= 0 && dt > 0.5) ((rx - lastRx) / dt).toLong().coerceAtLeast(0) else 0
        val txRate = if (lastTx >= 0 && dt > 0.5) ((tx - lastTx) / dt).toLong().coerceAtLeast(0) else 0
        lastRx = rx; lastTx = tx; lastAt = now

        val am = app.getSystemService(AudioManager::class.java)
        val nm = app.getSystemService(NotificationManager::class.java)
        val ringer = when (am.ringerMode) {
            AudioManager.RINGER_MODE_SILENT -> "silent"
            AudioManager.RINGER_MODE_VIBRATE -> "vibrate"
            else -> "normal"
        }
        return JSONObject().put("ok", true)
            .put("battery", if (level >= 0) level * 100 / scale else -1)
            .put("charging", status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL)
            .put("health", health(b?.getIntExtra(BatteryManager.EXTRA_HEALTH, 0) ?: 0))
            .put("temp", (b?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) ?: 0) / 10.0)
            .put("watts", Math.round(watts * 10) / 10.0).put("cycles", cycles)
            .put("storage_total", st.totalBytes).put("storage_free", st.availableBytes)
            .put("ram_total", mi.totalMem).put("ram_free", mi.availMem)
            .put("wifi", wifi).put("rssi", if (wifi) caps?.signalStrength ?: 0 else 0)
            .put("rx", rxRate).put("tx", txRate)
            .put("ringer", ringer)
            .put("dnd", nm.currentInterruptionFilter > NotificationManager.INTERRUPTION_FILTER_ALL)
            .put("torch", torchOn).put("has_torch", torchId != null)
            .put("vol", am.getStreamVolume(AudioManager.STREAM_MUSIC) * 100 / am.getStreamMaxVolume(AudioManager.STREAM_MUSIC))
            .put("volumes", JSONObject().apply { for ((k, s) in STREAMS) put(k, am.getStreamVolume(s) * 100 / am.getStreamMaxVolume(s)) })
            .put("full_in", if (Build.VERSION.SDK_INT >= 28) bm.computeChargeTimeRemaining().let { if (it > 0) it / 1000 else -1 } else -1)
            .put("saver", app.getSystemService(PowerManager::class.java).isPowerSaveMode)
            .put("ssid", if (wifi) ssid() else "")
    }

    private const val LOCATION = android.Manifest.permission.ACCESS_FINE_LOCATION

    /** The Wi-Fi network's name, or "" when unknown: Android shows it only to an app allowed Location, with Location on. */
    private fun ssid(): String {
        if (!has(LOCATION)) return ""
        @Suppress("DEPRECATION") val s = app.getSystemService(WifiManager::class.java).connectionInfo?.ssid ?: return ""
        return if (s == "<unknown ssid>") "" else s.removeSurrounding("\"")
    }

    /** The Wi-Fi networks the phone sees, strongest first. Same rule as the name: Location allowed and on. */
    fun wifiScan(): JSONObject {
        if (!has(LOCATION)) return ok(false, "Allow Location for Orbit Link on the phone to see Wi-Fi networks").put("fix", "location")
        if (!app.getSystemService(LocationManager::class.java).isLocationEnabled)
            return ok(false, "Turn on Location on the phone to see Wi-Fi networks")
        val wm = app.getSystemService(WifiManager::class.java)
        if (!wm.isWifiEnabled) return ok(true, "Wi-Fi is off on the phone").put("nets", JSONArray())
        @Suppress("DEPRECATION") wm.startScan()  // Android allows only a few a minute; the latest results answer anyway
        val now = ssid()
        @Suppress("DEPRECATION") val seen = wm.scanResults.map { Net(it.SSID ?: "", it.level, secured(it.capabilities ?: ""), it.SSID == now) }
        return ok().put("nets", JSONArray(wifiList(seen).map {
            JSONObject().put("ssid", it.ssid).put("level", bars(it.rssi)).put("secure", it.secure).put("now", it.now)
        }))
    }

    /** Battery saver: switched at once with the one-time WRITE_SECURE_SETTINGS grant (as adb_wifi), otherwise its switch
     *  opens on the phone, and the reply says what's missing. The next stats show what Android made of it. */
    fun saver(on: Boolean): JSONObject {
        if (has("android.permission.WRITE_SECURE_SETTINGS") &&
            runCatching { Settings.Global.putInt(app.contentResolver, "low_power", if (on) 1 else 0) }.getOrDefault(false))
            return JSONObject().put("ok", true).put("on", on)
        val w = if (on) "on" else "off"
        return show(Intent(Settings.ACTION_BATTERY_SAVER_SETTINGS), "Turn battery saver $w", "Tap, then switch it $w",
            "Switch it $w on the phone. To switch it from here, allow it once on the computer: " +
                "Settings → Reconnect on its own → Allow").asked()
    }

    private const val NO_MEDIA = "Allow photos and videos for Orbit Link on the phone to see what can be cleared"

    /** What could be cleared to make room, read only: photos and videos already backed up to a computer, big videos,
     *  old downloads and app installers. Biggest first; ids are MediaStore's. */
    fun cleanup(): JSONObject {
        if (!PhotoBackup.allowed()) return ok(false, NO_MEDIA)
        val now = System.currentTimeMillis() / 1000
        fun list(uri: Uri, where: String?, keep: (String, Long) -> Boolean = { _, _ -> true }) = JSONArray().also { out ->
            app.contentResolver.query(uri, arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME,
                MediaStore.MediaColumns.SIZE, MediaStore.MediaColumns.DATE_ADDED), where, null,
                "${MediaStore.MediaColumns.SIZE} DESC")?.use { c ->
                while (out.length() < 30 && c.moveToNext()) {
                    val name = c.getString(1) ?: ""
                    if (keep(name, c.getLong(3))) out.put(JSONObject().put("id", c.getLong(0).toString()).put("name", name)
                        .put("size", c.getLong(2)).put("time", c.getLong(3)))
                }
            }
        }
        val sent = PhotoBackup.sent()
        return ok().put("backed_up", JSONObject().put("count", sent.size).put("bytes", sent.sumOf { it.second }))
            .put("videos", list(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, "${MediaStore.MediaColumns.SIZE} >= ${300L shl 20}"))
            .put("downloads", list(MediaStore.Downloads.EXTERNAL_CONTENT_URI, null) { name, added -> staleDownload(name, added, now) })
    }

    /** Never deletes by itself: Android's own "Allow Orbit Link to delete N items?" comes up on the phone. That question
     *  takes only photos, videos and music; other downloads (installers, documents) the user deletes in Downloads. */
    fun cleanupFree(what: String, ids: JSONArray?): JSONObject {
        if (Build.VERSION.SDK_INT < 30) return ok(false, "Android 10 can't ask to delete from here: use the phone's Files app")
        if (!PhotoBackup.allowed()) return ok(false, NO_MEDIA)
        val uris = ArrayList<Uri>()
        var other = 0
        if (what == "backed_up") PhotoBackup.sent().mapTo(uris) { it.first }
        else {
            val want = (0 until minOf(ids?.length() ?: 0, 1000)).mapNotNull { ids!!.optString(it).toLongOrNull() }
            // numbers only, so they go into the query as they are
            if (want.isNotEmpty()) app.contentResolver.query(MediaStore.Files.getContentUri("external"),
                arrayOf(MediaStore.Files.FileColumns._ID, MediaStore.Files.FileColumns.MEDIA_TYPE),
                "${MediaStore.Files.FileColumns._ID} IN (${want.joinToString(",")})", null, null)?.use { c ->
                while (c.moveToNext()) when (c.getInt(1)) {
                    MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE -> MediaStore.Images.Media.EXTERNAL_CONTENT_URI
                    MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO -> MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                    MediaStore.Files.FileColumns.MEDIA_TYPE_AUDIO -> MediaStore.Audio.Media.EXTERNAL_CONTENT_URI
                    else -> { other++; null }
                }?.let { uris += ContentUris.withAppendedId(it, c.getLong(0)) }
            }
        }
        if (uris.isEmpty()) return if (other == 0) ok(false, "Nothing to clear: those are gone already")
            else show(Intent(DownloadManager.ACTION_VIEW_DOWNLOADS), "Free up space", "Tap, then delete the files you picked",
                "Delete them in Downloads on the phone").asked().put("count", 0)
        // shortcut: at most 1000 in one question (they travel inside it), the rest on the next go
        val pi = MediaStore.createDeleteRequest(app.contentResolver, uris.take(1000))
        val n = minOf(uris.size, 1000)
        return show(pi, "Free up space", "Tap to delete the $n ${if (n == 1) "item" else "items"} you picked on the computer",
            "Confirm on the phone" + if (other > 0) " · delete the other $other in Downloads" else "") {
            // Android 14+ starts a screen from someone else's PendingIntent in the background only when the sender says so
            val o = if (Build.VERSION.SDK_INT < 34) null else ActivityOptions.makeBasic().setPendingIntentBackgroundActivityStartMode(
                if (Build.VERSION.SDK_INT >= 36) ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOW_ALWAYS
                else @Suppress("DEPRECATION") ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED).toBundle()
            it.startIntentSender(pi.intentSender, null, Intent.FLAG_ACTIVITY_NEW_TASK, Intent.FLAG_ACTIVITY_NEW_TASK, 0, o)
        }.asked().put("count", n)
    }

    private val STREAMS = mapOf("media" to AudioManager.STREAM_MUSIC, "ring" to AudioManager.STREAM_RING,
        "notification" to AudioManager.STREAM_NOTIFICATION, "alarm" to AudioManager.STREAM_ALARM,
        "call" to AudioManager.STREAM_VOICE_CALL)

    /** One of the phone's volumes, 0..100. Ring and notifications can't change while Do not disturb holds them. */
    fun streamVol(name: String, pct: Int): JSONObject {
        val s = STREAMS[name] ?: return ok(false, "No such volume")
        val am = app.getSystemService(AudioManager::class.java)
        val min = if (Build.VERSION.SDK_INT >= 28) am.getStreamMinVolume(s) else 0
        val max = am.getStreamMaxVolume(s)
        return runCatching { am.setStreamVolume(s, ((pct.coerceIn(0, 100) * max + 50) / 100).coerceAtLeast(min), 0); ok() }
            .getOrElse { ok(false, "Turn off Do not disturb to change this volume") }
    }

    /** What fills the phone: photos, videos, music and downloads by size (from the media index), the rest as other. */
    fun storageDetail(): JSONObject {
        val st = StatFs(Environment.getDataDirectory().path)
        val out = JSONObject().put("ok", true).put("total", st.totalBytes).put("free", st.availableBytes)
        if (!PhoneSide.granted(PHOTOS)) return out.put("msg", "Allow photos and videos for Orbit Link to see what fills the phone")
        fun sum(uri: android.net.Uri) = runCatching {
            app.contentResolver.query(uri, arrayOf(MediaStore.MediaColumns.SIZE), null, null, null)?.use { c ->
                var n = 0L
                while (c.moveToNext()) n += c.getLong(0)
                n
            } ?: 0L
        }.getOrDefault(0L)
        return out.put("photos", sum(MediaStore.Images.Media.EXTERNAL_CONTENT_URI))
            .put("videos", sum(MediaStore.Video.Media.EXTERNAL_CONTENT_URI))
            .put("audio", sum(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI))
            // shortcut: Android 13+ shows an app only its own downloads and music without more permissions; the rest counts as other
            .put("downloads", sum(MediaStore.Downloads.EXTERNAL_CONTENT_URI))
    }

    fun mediaVolume(): Int {
        val am = app.getSystemService(AudioManager::class.java)
        return am.getStreamVolume(AudioManager.STREAM_MUSIC) * 100 / am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
    }

    private fun ok(v: Boolean = true, msg: String = "") = JSONObject().put("ok", v).put("msg", msg)

    fun ringer(mode: String): JSONObject {
        val am = app.getSystemService(AudioManager::class.java)
        val m = when (mode) {
            "silent" -> AudioManager.RINGER_MODE_SILENT
            "vibrate" -> AudioManager.RINGER_MODE_VIBRATE
            "normal" -> AudioManager.RINGER_MODE_NORMAL
            else -> return ok(false, "Unknown mode")
        }
        return try {
            am.ringerMode = m; ok()
        } catch (e: SecurityException) {
            ok(false, "On the phone, allow Orbit Link in Settings → Do Not Disturb access")
        }
    }

    fun dnd(on: Boolean): JSONObject {
        val l = PhoneSide.listener ?: return ok(false, "Turn on notification access for Orbit Link on the phone")
        l.requestInterruptionFilter(if (on) NotificationManager.INTERRUPTION_FILTER_PRIORITY else NotificationManager.INTERRUPTION_FILTER_ALL)
        return ok()
    }

    fun torch(on: Boolean): JSONObject {
        val id = torchId ?: return ok(false, "This phone has no flashlight")
        return runCatching { app.getSystemService(CameraManager::class.java).setTorchMode(id, on); ok() }
            .getOrElse { ok(false, "The camera is busy") }
    }

    /** Turns Wireless debugging back on (Android switches it off after a reboot or a Wi-Fi change), so the
     *  laptop reconnects with the key it already paired instead of asking for a new PIN. Needs a one-time
     *  WRITE_SECURE_SETTINGS grant, which the laptop's Orbit offers as a button. */
    fun adbWifi(): JSONObject {
        if (app.checkSelfPermission("android.permission.WRITE_SECURE_SETTINGS") != PackageManager.PERMISSION_GRANTED)
            return ok(false, "needs setup")
        return runCatching { android.provider.Settings.Global.putInt(app.contentResolver, "adb_wifi_enabled", 1); ok() }
            .getOrElse { ok(false, it.message ?: "Android refused") }
    }

    val PHOTOS = if (android.os.Build.VERSION.SDK_INT >= 33) "android.permission.READ_MEDIA_IMAGES"
    else "android.permission.READ_EXTERNAL_STORAGE"

    private fun has(p: String) = app.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    // the computer asks for the same thumbnails again and again (albums took half a second each time)
    private val thumbs = object : android.util.LruCache<String, String>(4_000_000) {
        override fun sizeOf(key: String, value: String) = value.length
    }

    /** A photo's thumbnail as base64 JPEG; `changed` (its modified time) makes an edited photo a new one. */
    private fun thumb(uri: Uri, changed: Long, px: Int, quality: Int): String? {
        val key = "$uri:$changed:$px"
        return thumbs.get(key) ?: runCatching {
            val bmp = app.contentResolver.loadThumbnail(uri, Size(px, px), null)
            val bytes = java.io.ByteArrayOutputStream().also { bmp.compress(android.graphics.Bitmap.CompressFormat.JPEG, quality, it) }
            Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP)
        }.getOrNull()?.also { thumbs.put(key, it) }
    }

    /** The newest photos (camera, screenshots, downloads: the whole gallery) as small thumbnails. */
    fun gallery(n: Int, offset: Int = 0, album: String = ""): JSONObject {
        if (!has(PHOTOS)) return ok(false, "Allow photos in Orbit Link on the phone")
        val base = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        val out = JSONArray()
        app.contentResolver.query(base, arrayOf(MediaStore.Images.Media._ID, MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.DATE_ADDED, MediaStore.Images.Media.DATE_MODIFIED), if (album.isEmpty()) null else "${MediaStore.Images.Media.BUCKET_ID} = ?",
            if (album.isEmpty()) null else arrayOf(album), "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
            if (offset > 0 && !c.moveToPosition(offset - 1)) return ok().put("photos", out) // past the last photo
            while (c.moveToNext() && out.length() < n.coerceIn(1, 24)) {
                val uri = ContentUris.withAppendedId(base, c.getLong(0))
                val small = thumb(uri, c.getLong(3), 240, 75) ?: continue
                out.put(JSONObject().put("id", c.getLong(0)).put("name", c.getString(1)).put("time", c.getLong(2))
                    .put("thumb", small))
            }
        }
        return ok().put("photos", out)
    }

    /** Albums as the phone's gallery groups them (Camera, Screenshots, WhatsApp Images…), newest first. */
    fun albums(): JSONObject {
        if (!has(PHOTOS)) return ok(false, "Allow photos in Orbit Link on the phone")
        data class Album(val name: String, val cover: Long, val changed: Long, var count: Int)
        val seen = LinkedHashMap<String, Album>()
        val base = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        app.contentResolver.query(base, arrayOf(MediaStore.Images.Media.BUCKET_ID, MediaStore.Images.Media.BUCKET_DISPLAY_NAME,
            MediaStore.Images.Media._ID, MediaStore.Images.Media.DATE_MODIFIED), null, null,
            "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
            while (c.moveToNext()) {
                val id = c.getString(0) ?: continue
                seen.getOrPut(id) { Album(c.getString(1) ?: "Other", c.getLong(2), c.getLong(3), 0) }.count++
            }
        }
        val out = JSONArray()
        seen.entries.take(60).forEach { (id, a) ->
            // the newest photo in the album is its cover, as in the phone's own gallery
            val cover = thumb(ContentUris.withAppendedId(base, a.cover), a.changed, 220, 72) ?: ""
            out.put(JSONObject().put("id", id).put("name", a.name).put("count", a.count).put("cover", cover))
        }
        return ok().put("albums", out)
    }

    /** Contact photos (the small ones the dialer shows) for numbers the laptop lists; numbers without one are left out. */
    fun contactPhotos(numbers: JSONArray?): JSONObject {
        if (!has("android.permission.READ_CONTACTS")) return ok(false, "Allow contacts in Orbit Link on the phone")
        val out = JSONObject()
        for (i in 0 until minOf(numbers?.length() ?: 0, 200)) {
            val num = numbers!!.optString(i).takeIf { it.isNotBlank() } ?: continue
            runCatching {
                val look = Uri.withAppendedPath(android.provider.ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(num))
                app.contentResolver.query(look, arrayOf(android.provider.ContactsContract.PhoneLookup.PHOTO_THUMBNAIL_URI),
                    null, null, null)?.use { c ->
                    val photo = if (c.moveToFirst()) c.getString(0) else null
                    if (photo != null) app.contentResolver.openInputStream(Uri.parse(photo))?.use {
                        out.put(num, Base64.encodeToString(it.readBytes(), Base64.NO_WRAP))
                    }
                }
            }
        }
        return ok().put("photos", out)
    }

    private val storage get() = android.os.Environment.getExternalStorageDirectory().canonicalFile

    /** A file or folder inside shared storage, or null for anything outside it ("../", links out). */
    fun storageFile(rel: String): java.io.File? =
        java.io.File(storage, rel.trimStart('/')).canonicalFile.takeIf { it == storage || it.path.startsWith(storage.path + "/") }

    /** One folder of the phone's storage: folders first, then files, newest first. */
    fun files(rel: String): JSONObject {
        if (!OrbitLink.canReadWallpaper()) return ok(false, "Allow \"All files access\" for Orbit Link on the phone")
        val dir = storageFile(rel)?.takeIf { it.isDirectory } ?: return ok(false, "That folder isn't there")
        val out = JSONArray()
        (dir.listFiles() ?: emptyArray()).filter { !it.name.startsWith(".") }
            .sortedWith(compareBy<java.io.File>({ !it.isDirectory }, { -it.lastModified() })).take(400).forEach {
                out.put(JSONObject().put("name", it.name).put("dir", it.isDirectory)
                    .put("size", if (it.isDirectory) (it.list()?.size ?: 0).toLong() else it.length())
                    .put("date", it.lastModified()))
            }
        return ok().put("path", dir.relativeTo(storage).path).put("files", out)
    }

    fun photoUri(id: Long): Uri? = if (has(PHOTOS)) ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id) else null

    /** Recent calls, newest first. */
    fun calls(n: Int): JSONObject {
        if (!has("android.permission.READ_CALL_LOG")) return ok(false, "Allow calls in Orbit Link on the phone")
        val out = JSONArray()
        app.contentResolver.query(CallLog.Calls.CONTENT_URI, arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME,
            CallLog.Calls.TYPE, CallLog.Calls.DATE, CallLog.Calls.DURATION), null, null, "${CallLog.Calls.DATE} DESC")?.use { c ->
            while (c.moveToNext() && out.length() < n.coerceIn(1, 30)) {
                val type = when (c.getInt(2)) {
                    CallLog.Calls.INCOMING_TYPE -> "in"
                    CallLog.Calls.OUTGOING_TYPE -> "out"
                    else -> "missed"
                }
                out.put(JSONObject().put("number", c.getString(0) ?: "").put("name", c.getString(1) ?: "")
                    .put("type", type).put("time", c.getLong(3) / 1000).put("secs", c.getLong(4)))
            }
        }
        return ok().put("calls", out)
    }

    /** Rings out from the phone; you talk on the phone (or its Bluetooth headset). */
    fun call(number: String): JSONObject {
        if (!has("android.permission.CALL_PHONE")) return ok(false, "Allow calls in Orbit Link on the phone")
        if (!number.matches(Regex("[+0-9*#() -]{2,30}"))) return ok(false, "That isn't a phone number")
        app.getSystemService(TelecomManager::class.java).placeCall(Uri.fromParts("tel", number.filter { it != ' ' }, null), Bundle())
        return ok()
    }

    fun mediaVol(pct: Int): JSONObject {
        val am = app.getSystemService(AudioManager::class.java)
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        am.setStreamVolume(AudioManager.STREAM_MUSIC, (pct.coerceIn(0, 100) * max + 50) / 100, 0)
        return ok()
    }

    /** Android won't let an app switch the hotspot on, so put the switch one tap away on the phone. */
    fun hotspotPrompt(): JSONObject {
        val tether = Intent().setComponent(ComponentName("com.android.settings", "com.android.settings.TetherSettings"))
        val target = if (tether.resolveActivity(app.packageManager) != null) tether else Intent(Settings.ACTION_WIRELESS_SETTINGS)
        return show(target, "Turn on the hotspot for your computer", "Tap, then switch Wi-Fi hotspot on")
    }

    /** Puts one of the phone's screens in front, asked from the computer. Android lets an app do that from the background
     *  only with its Accessibility service on (or while it's on screen), so otherwise a notification to tap. `msg`: the reply's. */
    fun show(i: Intent, title: String, text: String, msg: String = ""): JSONObject {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val pi = PendingIntent.getActivity(app, 3, i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return show(pi, title, text, msg) { it.startActivity(i) }
    }

    private fun show(pi: PendingIntent, title: String, text: String, msg: String, start: (Context) -> Unit): JSONObject {
        val nm = app.getSystemService(NotificationManager::class.java)
        val tap = {
            nm.areNotificationsEnabled().also { if (it) nm.notify(9, Notification.Builder(app, PhoneSide.CH_RING)
                .setSmallIcon(R.drawable.ic_stat_orbit).setContentTitle(title).setContentText(text)
                .setContentIntent(pi).setAutoCancel(true).build()) }
        }
        val from = ControlService.self ?: app.takeIf { OrbitLink.foreground }
        if (from != null) main.post { if (runCatching { start(from) }.isFailure) tap() }
        else if (!tap()) return ok(false, "Allow Orbit Link's notifications on the phone")
        return ok(true, msg)
    }

    /** The reply to a request the user still answers on the phone. */
    private fun JSONObject.asked() = if (optBoolean("ok")) put("asked", true) else this
}

/** A Wi-Fi network the phone sees. */
data class Net(val ssid: String, val rssi: Int, val secure: Boolean, val now: Boolean)

/** One per name (its strongest access point), hidden ones dropped, strongest first, at most 12. */
fun wifiList(seen: List<Net>) = seen.filter { n -> n.ssid.any { it > ' ' } }.sortedByDescending { it.rssi }.distinctBy { it.ssid }.take(12)

/** Signal bars 0..4, the same steps as the computer's Wi-Fi card. */
fun bars(rssi: Int) = when {
    rssi >= -55 -> 4
    rssi >= -67 -> 3
    rssi >= -75 -> 2
    rssi >= -85 -> 1
    else -> 0
}

/** Needs a password (WEP, WPA, WPA3, enterprise); open and Enhanced Open (OWE) networks don't. */
fun secured(caps: String) = listOf("WEP", "PSK", "EAP", "SAE").any { it in caps }

/** A download worth offering to clear: older than a year, or an app's installer (of any age: it was installed or never will be). */
fun staleDownload(name: String, added: Long, now: Long) = name.endsWith(".apk", ignoreCase = true) || now - added > 365L * 86400

package local.orbit

import android.app.ActivityManager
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
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.TrafficStats
import android.os.Build
import android.os.BatteryManager
import android.os.Environment
import android.os.Handler
import android.os.Looper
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

    /** The newest photos (camera, screenshots, downloads: the whole gallery) as small thumbnails. */
    fun gallery(n: Int, offset: Int = 0, album: String = ""): JSONObject {
        if (!has(PHOTOS)) return ok(false, "Allow photos in Orbit Link on the phone")
        val base = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        val out = JSONArray()
        app.contentResolver.query(base, arrayOf(MediaStore.Images.Media._ID, MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.DATE_ADDED), if (album.isEmpty()) null else "${MediaStore.Images.Media.BUCKET_ID} = ?",
            if (album.isEmpty()) null else arrayOf(album), "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
            if (offset > 0 && !c.moveToPosition(offset - 1)) return ok().put("photos", out) // past the last photo
            while (c.moveToNext() && out.length() < n.coerceIn(1, 24)) {
                val uri = ContentUris.withAppendedId(base, c.getLong(0))
                val thumb = runCatching { app.contentResolver.loadThumbnail(uri, Size(240, 240), null) }.getOrNull() ?: continue
                val bytes = java.io.ByteArrayOutputStream().also { thumb.compress(android.graphics.Bitmap.CompressFormat.JPEG, 75, it) }
                out.put(JSONObject().put("id", c.getLong(0)).put("name", c.getString(1)).put("time", c.getLong(2))
                    .put("thumb", Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP)))
            }
        }
        return ok().put("photos", out)
    }

    /** Albums as the phone's gallery groups them (Camera, Screenshots, WhatsApp Images…), newest first. */
    fun albums(): JSONObject {
        if (!has(PHOTOS)) return ok(false, "Allow photos in Orbit Link on the phone")
        data class Album(val name: String, val cover: Long, var count: Int)
        val seen = LinkedHashMap<String, Album>()
        val base = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        app.contentResolver.query(base, arrayOf(MediaStore.Images.Media.BUCKET_ID, MediaStore.Images.Media.BUCKET_DISPLAY_NAME,
            MediaStore.Images.Media._ID), null, null, "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
            while (c.moveToNext()) {
                val id = c.getString(0) ?: continue
                seen.getOrPut(id) { Album(c.getString(1) ?: "Other", c.getLong(2), 0) }.count++
            }
        }
        val out = JSONArray()
        seen.entries.take(60).forEach { (id, a) ->
            // the newest photo in the album is its cover, as in the phone's own gallery
            val cover = runCatching { app.contentResolver.loadThumbnail(ContentUris.withAppendedId(base, a.cover), Size(220, 220), null) }
                .getOrNull()?.let { bmp ->
                    java.io.ByteArrayOutputStream().also { bmp.compress(android.graphics.Bitmap.CompressFormat.JPEG, 72, it) }
                        .toByteArray().let { Base64.encodeToString(it, Base64.NO_WRAP) }
                } ?: ""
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
        val pi = PendingIntent.getActivity(app, 3, target.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
        val nm = app.getSystemService(NotificationManager::class.java)
        if (android.os.Build.VERSION.SDK_INT >= 33 && !PhoneSide.granted(android.Manifest.permission.POST_NOTIFICATIONS))
            return ok(false, "Allow Orbit Link's notifications on the phone")
        nm.notify(9, Notification.Builder(app, PhoneSide.CH_RING).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle("Turn on the hotspot for your laptop").setContentText("Tap, then switch Wi-Fi hotspot on")
            .setContentIntent(pi).setAutoCancel(true).build())
        return ok()
    }
}

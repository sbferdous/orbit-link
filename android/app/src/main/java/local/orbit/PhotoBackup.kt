package local.orbit

import android.content.ContentUris
import android.content.Context
import android.database.ContentObserver
import android.net.ConnectivityManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.MediaStore
import androidx.core.content.edit
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

/**
 * The camera's photos and videos go to one computer by themselves, into its Pictures/Orbit backup/<this phone>/<month>:
 * your own copy, no cloud. Only over Wi-Fi (not mobile data or a hotspot) and not in battery saver; it runs when the
 * phone links to that computer and when a new photo is taken. Each is marked done only once the computer has it.
 */
object PhotoBackup {
    val status = MutableStateFlow("")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var app: Context
    @Volatile private var running: Job? = null

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        // a photo just taken: back it up soon (several in a row make one run)
        app.contentResolver.registerContentObserver(MediaStore.Files.getContentUri("external"), true,
            object : ContentObserver(Handler(Looper.getMainLooper())) {
                override fun onChange(selfChange: Boolean) = kick()
            })
    }

    private fun prefs() = app.getSharedPreferences("orbit", Context.MODE_PRIVATE)

    /** Backing up to the computer this phone is linked with now. */
    fun wanted() = ::app.isInitialized && prefs().getString("backup_fp", null).let { it != null && it == prefs().getString("fp", null) }

    fun set(on: Boolean) {
        prefs().edit { if (on) putString("backup_fp", prefs().getString("fp", "")) else remove("backup_fp") }
        status.value = ""
        if (on) kick()
    }

    fun kick() {
        if (!wanted() || running?.isActive == true) return
        running = scope.launch {
            delay(3_000)
            runCatching { run() }
        }
    }

    private fun allowed() = PhoneSide.granted(PhoneControls.PHOTOS) &&
        (Build.VERSION.SDK_INT < 33 || PhoneSide.granted("android.permission.READ_MEDIA_VIDEO"))

    /** Why it can't run now, or null. */
    private fun blocked(): String? = when {
        !allowed() -> "Allow photos and videos for Orbit Link first"
        !OrbitLink.online -> "Waits for the computer"
        app.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered -> "Waits for Wi-Fi"
        app.getSystemService(PowerManager::class.java).isPowerSaveMode -> "Waits until battery saver is off"
        else -> null
    }

    private class Item(val id: Long, val video: Boolean, val name: String, val size: Long, val taken: Long)

    private fun after(last: Long): List<Item> {
        val cols = arrayOf(MediaStore.Files.FileColumns._ID, MediaStore.Files.FileColumns.MEDIA_TYPE,
            MediaStore.Files.FileColumns.DISPLAY_NAME, MediaStore.Files.FileColumns.SIZE,
            MediaStore.Files.FileColumns.DATE_TAKEN, MediaStore.Files.FileColumns.DATE_ADDED)
        val camera = "${MediaStore.Files.FileColumns._ID} > ? AND ${MediaStore.Files.FileColumns.MEDIA_TYPE} IN (1, 3) " +
            "AND ${MediaStore.Files.FileColumns.RELATIVE_PATH} LIKE 'DCIM/%' AND ${MediaStore.Files.FileColumns.IS_PENDING} = 0"
        val out = ArrayList<Item>()
        app.contentResolver.query(MediaStore.Files.getContentUri("external"), cols, camera, arrayOf(last.toString()),
            "${MediaStore.Files.FileColumns._ID} ASC")?.use { c ->
            while (c.moveToNext()) out += Item(c.getLong(0), c.getInt(1) == 3, c.getString(2) ?: "photo", c.getLong(3),
                if (c.isNull(4)) c.getLong(5) * 1000 else c.getLong(4))
        }
        return out
    }

    /** The computer has handled everything sent before this: it answers in order. */
    private suspend fun received(): Boolean = withTimeoutOrNull(60_000) {
        val done = CompletableDeferred<Boolean>()
        OrbitLink.request(JSONObject().put("t", "ping")) { done.complete(true) }
        done.await()
    } ?: false

    private suspend fun run() {
        val phone = "${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} ${Build.MODEL}"
        val month = java.text.SimpleDateFormat("yyyy-MM", java.util.Locale.ROOT)
        var n = 0
        while (wanted()) {
            blocked()?.let { status.value = it; return }
            val todo = after(prefs().getLong("backup_last", 0))
            if (todo.isEmpty()) break
            for ((i, it) in todo.withIndex()) {
                if (!wanted() || blocked() != null) break
                status.value = "Backing up ${i + 1} of ${todo.size}"
                val uri = ContentUris.withAppendedId(if (it.video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                    else MediaStore.Images.Media.EXTERNAL_CONTENT_URI, it.id)
                val dir = "Orbit backup/$phone/${month.format(java.util.Date(it.taken))}"
                // deleted since it was listed (its row lingers a while): nothing to keep, and it mustn't block the rest
                val there = runCatching { app.contentResolver.openFileDescriptor(uri, "r")?.close() != null }.getOrDefault(false)
                if (there && (!PhoneSide.sendFile(uri, dir, known = it.name to it.size, backup = true) || !received())) break
                prefs().edit { putLong("backup_last", it.id) }
                if (there) n++
            }
            if (blocked() != null) break
        }
        if (n > 0) OrbitLink.send(JSONObject().put("t", "files_done").put("name", "Photo backup").put("n", n))
        status.value = blocked() ?: "Up to date"
    }
}

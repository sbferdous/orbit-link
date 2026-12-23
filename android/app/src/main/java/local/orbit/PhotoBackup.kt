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

    @Synchronized fun kick() {
        if (!wanted() || running?.isActive == true) return
        running = scope.launch {
            delay(3_000)
            runCatching { run() }
        }
    }

    fun allowed() = PhoneSide.granted(PhoneControls.PHOTOS) &&
        (Build.VERSION.SDK_INT < 33 || PhoneSide.granted("android.permission.READ_MEDIA_VIDEO"))

    /** Why it can't run now, or null. */
    private fun blocked(): String? = when {
        !allowed() -> "Allow photos and videos for Orbit Link first"
        !OrbitLink.online -> "Waits for the computer"
        app.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered -> "Waits for Wi-Fi"
        app.getSystemService(PowerManager::class.java).isPowerSaveMode -> "Waits until battery saver is off"
        else -> null
    }

    private class Item(val id: Long, val mark: Long, val video: Boolean, val name: String, val taken: Long)

    /** Done up to this mark. Android 11+: the change counter, which counts a photo when it is finished or moved into
     *  DCIM (a long video's id comes before the photos taken while it records). Android 10: the id. */
    private val markCol = if (Build.VERSION.SDK_INT >= 30) MediaStore.MediaColumns.GENERATION_MODIFIED else MediaStore.Files.FileColumns._ID
    private val markKey = if (Build.VERSION.SDK_INT >= 30) "backup_gen" else "backup_last"

    private fun after(last: Long): List<Item> {
        val cols = arrayOf(MediaStore.Files.FileColumns._ID, markCol, MediaStore.Files.FileColumns.MEDIA_TYPE,
            MediaStore.Files.FileColumns.DISPLAY_NAME, MediaStore.Files.FileColumns.DATE_TAKEN, MediaStore.Files.FileColumns.DATE_ADDED)
        val out = ArrayList<Item>()
        app.contentResolver.query(MediaStore.Files.getContentUri("external"), cols, "$markCol > ? AND $CAMERA", arrayOf(last.toString()),
            "$markCol ASC")?.use { c ->
            while (c.moveToNext()) out += Item(c.getLong(0), c.getLong(1), c.getInt(2) == 3, c.getString(3) ?: "photo",
                if (c.isNull(4)) c.getLong(5) * 1000 else c.getLong(4))
        }
        return out
    }

    /** The camera's finished photos and videos: what the backup copies. */
    private const val CAMERA = "${MediaStore.Files.FileColumns.MEDIA_TYPE} IN (1, 3) " +
        "AND ${MediaStore.Files.FileColumns.RELATIVE_PATH} LIKE 'DCIM/%' AND ${MediaStore.Files.FileColumns.IS_PENDING} = 0"

    /** Photos and videos already on a computer and still on this phone, with their sizes. There's no list of each one:
     *  everything up to the mark was copied, except what was too big. Changed since (edited): above the mark again. */
    fun sent(): List<Pair<android.net.Uri, Long>> {
        val last = if (::app.isInitialized) prefs().getLong(markKey, 0) else 0
        if (last <= 0) return emptyList()  // never backed up
        val out = ArrayList<Pair<android.net.Uri, Long>>()
        app.contentResolver.query(MediaStore.Files.getContentUri("external"), arrayOf(MediaStore.Files.FileColumns._ID,
            MediaStore.Files.FileColumns.MEDIA_TYPE, MediaStore.Files.FileColumns.SIZE),
            "$markCol <= ? AND $CAMERA AND ${MediaStore.Files.FileColumns.SIZE} <= $MAX", arrayOf(last.toString()), null)?.use { c ->
            while (c.moveToNext()) out += ContentUris.withAppendedId(if (c.getInt(1) == 3) MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                else MediaStore.Images.Media.EXTERNAL_CONTENT_URI, c.getLong(0)) to c.getLong(2)
        }
        return out
    }

    /** The computer has it on disk: asked after the file ends, and it answers in order. */
    private suspend fun saved(fid: String): Boolean = withTimeoutOrNull(60_000) {
        val done = CompletableDeferred<Boolean>()
        OrbitLink.request(JSONObject().put("t", "file_saved").put("fid", fid)) { done.complete(it.optBoolean("ok")) }
        done.await()
    } ?: false

    private suspend fun run() {
        val phone = "${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} ${Build.MODEL}"
        val month = java.text.SimpleDateFormat("yyyy-MM", java.util.Locale.ROOT)
        var n = 0
        var tooBig = 0
        var stuck: String? = null
        run@ while (wanted()) {
            blocked()?.let { status.value = it; return }
            val todo = after(prefs().getLong(markKey, 0))
            if (todo.isEmpty()) break
            for ((i, it) in todo.withIndex()) {
                if (!wanted() || blocked() != null) break@run
                status.value = "Backing up ${i + 1} of ${todo.size}"
                val uri = ContentUris.withAppendedId(if (it.video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                    else MediaStore.Images.Media.EXTERNAL_CONTENT_URI, it.id)
                val dir = "Orbit backup/$phone/${month.format(java.util.Date(it.taken))}"
                // its real size; none: deleted since it was listed (its row lingers a while), nothing to keep
                val size = runCatching { app.contentResolver.openFileDescriptor(uri, "r")?.use { f -> f.statSize } }.getOrNull()
                if (size != null && size > MAX) tooBig++  // the computer takes up to 4 GB a file
                else if (size != null) {
                    val fid = java.util.UUID.randomUUID().toString().replace("-", "").take(12)
                    if (!PhoneSide.sendFile(uri, dir, known = it.name to size, backup = true, fid = fid) || !saved(fid)) {
                        stuck = it.name  // not counted as done: tried again on the next photo or link, not in a loop
                        break@run
                    }
                    n++
                }
                prefs().edit { putLong(markKey, it.mark) }
            }
        }
        if (n > 0) OrbitLink.send(JSONObject().put("t", "files_done").put("name", "Photo backup").put("n", n))
        status.value = blocked() ?: stuck?.let { "Couldn't back up $it; tries again later" }
            ?: ("Up to date" + if (tooBig > 0) " · $tooBig too big to copy (over 4 GB)" else "")
    }

    private const val MAX = 4L shl 30
}

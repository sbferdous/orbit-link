package local.orbit

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** Tells the user when a newer Orbit Link is on GitHub. Asks once a day; sends nothing but the request itself. */
object Updates {
    const val APK_URL = "https://github.com/sbferdous/orbit-link/releases/latest/download/orbit-link.apk"
    // the page redirects to .../releases/tag/vX.Y.Z; unlike GitHub's API it has no per-address limit (shared mobile IPs)
    private const val LATEST = "https://github.com/sbferdous/orbit-link/releases/latest"
    private const val DAY = 24 * 3600 * 1000L

    /** The newer version's number, or null when this one is current. */
    val available = MutableStateFlow<String?>(null)

    /** "0.1.10" > "0.1.9"; a leading "v" and anything after "-" are ignored. */
    fun newer(remote: String, local: String): Boolean {
        fun parts(v: String) = v.removePrefix("v").substringBefore('-').split('.').map { it.toIntOrNull() ?: 0 }
        val r = parts(remote); val l = parts(local)
        for (i in 0 until maxOf(r.size, l.size)) {
            val a = r.getOrElse(i) { 0 }; val b = l.getOrElse(i) { 0 }
            if (a != b) return a > b
        }
        return false
    }

    fun check(ctx: Context) {
        val prefs = ctx.getSharedPreferences("updates", Context.MODE_PRIVATE)
        val mine = ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: return
        prefs.getString("latest", null)?.takeIf { newer(it, mine) }?.let { available.value = it.removePrefix("v") }
        if (System.currentTimeMillis() - prefs.getLong("checked", 0) < DAY) return
        thread(isDaemon = true) {
            runCatching {
                val http = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).followRedirects(false).build()
                val where = http.newCall(Request.Builder().url(LATEST).head().build())
                    .execute().use { it.header("Location") } ?: return@thread
                val tag = where.substringAfterLast("/tag/", "").ifEmpty { return@thread }
                prefs.edit().putString("latest", tag).putLong("checked", System.currentTimeMillis()).apply()
                if (!newer(tag, mine)) { available.value = null; return@thread }
                val v = tag.removePrefix("v")
                available.value = v
                if (prefs.getString("told", null) != v) {  // say it once per version; the Settings row stays
                    prefs.edit().putString("told", v).apply()
                    OrbitLink.toast.value = "Orbit Link $v is available. Settings → Update"
                }
            }  // offline or GitHub down: try again next launch
        }
    }
}

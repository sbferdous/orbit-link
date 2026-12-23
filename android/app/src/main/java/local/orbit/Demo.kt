package local.orbit

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Shader
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.sin

/** A made-up laptop, for screenshots and films (debug builds only, see MainActivity). Nothing here reaches a real one. */
object Demo {
    var on = false
        private set

    var pc = false  // a desktop computer: no battery

    fun start() {
        on = true
        OrbitLink.laptopName.value = "ThinkPad"
        Lyrics.sample = Lyrics.Found(listOf(0L to "We said we'd leave by seven", 11_000L to "Now it's half past ten", 16_000L to "The kettle's on again",
            21_000L to "You can't find your keys", 26_000L to "And I don't mind at all", 31_000L to "The street can keep its lights on", 37_000L to "We were always late",
            43_000L to "So pour another cup and tell me everything you never said"), "", false)
        OrbitLink.lapWall.value = scene(0xFFD9574F, 0xFFF5B08C, 0xFF2F7D6C, 0xFF22504D)
        playing(true)
        repeat(32) { answer(JSONObject().put("t", "top")) }
        OrbitLink.peers.value = listOf(Peer("demo", "Pixel 8", 64, true))
        OrbitLink.commands.value = listOf("lock" to "Lock screen", "mute" to "Mute / unmute", "screenshot" to "Screenshot",
            "term" to "Terminal", "sleep" to "Sleep").map { (id, name) ->
            JSONObject().put("id", id).put("name", name).put("confirm", id == "sleep")
                .put("icon", mapOf("mute" to "volume_off", "term" to "terminal", "sleep" to "bedtime")[id] ?: id)
        }
        val now = System.currentTimeMillis() / 1000
        OrbitLink.notes.value = listOf(
            JSONObject().put("id", "n1").put("title", "Shopping").put("pinned", true).put("time", now).put("items",
                JSONArray(listOf("Rice" to true, "Lentils" to true, "Milk" to false, "Tea" to false).map { (t, d) -> JSONObject().put("text", t).put("done", d) })),
            JSONObject().put("id", "n2").put("title", "Call the plumber").put("time", now - 900).put("remind", now + 7200),
            JSONObject().put("id", "n3").put("text", "Hill walk on Sunday").put("time", now - 4000),
            JSONObject().put("id", "n4").put("title", "Send the invoice").put("time", now - 9000).put("done", true))
        OrbitLink.state.value = LinkState.Online
    }

    /** Plays along with the controls that make sense on their own. */
    fun sent(m: JSONObject) {
        val was = OrbitLink.stats.value ?: return
        when (m.optString("t")) {
            "media" -> if (m.optString("a") == "PlayPause") playing(was.optJSONObject("media")?.optString("status") != "Playing")
            "volume" -> OrbitLink.stats.value = JSONObject(was.toString()).put("volume", JSONObject().put("pct", m.optInt("v")).put("muted", false))
            "brightness" -> OrbitLink.stats.value = JSONObject(was.toString()).put("brightness", m.optInt("v"))
        }
    }

    /** The laptop's status, with its music playing or paused. */
    private fun playing(yes: Boolean) {
        OrbitLink.stats.value = JSONObject().put("model", if (pc) "Custom PC" else "ThinkPad T480").put("cpu", 7).put("kind", if (pc) "desktop" else "laptop")
            .put("battery", if (pc) JSONObject.NULL else JSONObject().put("pct", 81).put("status", "Discharging"))
            .put("volume", JSONObject().put("pct", 62).put("muted", false)).put("brightness", 70)
            .put("mem", JSONObject().put("pct", 41))
            .put("media", JSONObject().put("player", "demo").put("title", "Half Past Ten").put("artist", "The Sample Band")
                .put("album", "Made Up").put("status", if (yes) "Playing" else "Paused").put("len", 201000).put("pos", 13000).put("art", "demo"))
    }

    val messages: JSONArray get() = JSONArray().put(JSONObject().put("key", "demo").put("app", "Messages").put("title", "Plumber").put("reply", true)
        .put("text", "I can come Thursday at 10. Leave the cupboard under the sink empty please."))

    private var tick = 0
    private var mode = "balanced"
    private var sleepAt = 0L

    fun answer(m: JSONObject): JSONObject? = when (m.optString("t")) {
        "power_info" -> if (pc) JSONObject().put("mode", mode).put("modes", JSONArray(listOf("power-saver", "balanced", "performance"))).put("uptime", 18_720)
            .put("disk", JSONObject().put("free", 412_000_000_000).put("total", 1_000_000_000_000)).put("sleep_at", sleepAt)
            .put("hours", JSONArray(listOf(12, 8, 0, 0, 0, 0, 0, 0, 0, 14, 22, 35, 31, 18, 26, 44, 71, 63, 38, 20, 24, 41, 33, 27)
                .map { p -> if (p == 0) JSONObject.NULL else JSONArray(listOf(p, false)) })) else JSONObject().put("watts", 8.4).put("left", mapOf("power-saver" to 215, "balanced" to 160)[mode] ?: 110).put("mode", mode)
            .put("modes", JSONArray(listOf("power-saver", "balanced", "performance")))
            .put("hours", JSONArray(listOf(58, 55, 51, 47, 44, 40, 37, 46, 57, 68, 79, 88, 95, 100, 98, 97, 95, 93, 91, 89, 87, 85, 83, 81)
                .mapIndexed { i, p -> JSONArray(listOf(p, i in 7..13)) }))
        "sleep_in" -> { sleepAt = if (m.optInt("min") == 0) 0 else System.currentTimeMillis() / 1000 + m.optInt("min") * 60; JSONObject().put("ok", true).put("sleep_at", sleepAt) }
        "power_mode" -> { mode = m.optString("mode"); JSONObject().put("ok", true) }
        "top" -> {
            tick++
            val c = 22 + 14 * sin(tick * .9) + 8 * sin(tick * 2.3)
            logLoad(c.toFloat(), (43 + 2 * sin(tick * .4)).toFloat())
            JSONObject().put("cpu", c).put("cores", JSONArray((0 until 8).map { (c + 18 * sin(tick * 1.7 + it)).toInt().coerceIn(3, 96) }))
                .put("temp", JSONObject().put("cpu", 47)).put("mem", JSONObject().put("total", 15_700_000_000).put("used", 6_500_000_000 + (3e8 * sin(tick * .4)).toLong()))
        }
        "sound" -> JSONObject().put("mic", JSONObject().put("pct", 45).put("muted", false)).put("outputs", JSONArray(listOf(
            JSONObject().put("id", 1).put("name", "Speaker").put("on", true), JSONObject().put("id", 2).put("name", "Headphones").put("on", false),
            JSONObject().put("id", 3).put("name", "HDMI / DisplayPort 1 Output").put("on", false))))
        "lapart" -> JSONObject().put("data", java.io.ByteArrayOutputStream().let { o ->
            scene(0xFF5B4FD8, 0xFFB48CF2, 0xFF8A7A35, 0xFF5A6228).compress(Bitmap.CompressFormat.PNG, 100, o)
            android.util.Base64.encodeToString(o.toByteArray(), android.util.Base64.NO_WRAP)
        })
        else -> null
    }

    /** A drawn landscape: sky, sun, two hills. */
    private fun scene(top: Long, low: Long, hill: Long, near: Long): Bitmap = Bitmap.createBitmap(640, 400, Bitmap.Config.ARGB_8888).also { b ->
        val c = Canvas(b); val p = Paint(Paint.ANTI_ALIAS_FLAG)
        p.shader = LinearGradient(0f, 0f, 0f, 300f, top.toInt(), low.toInt(), Shader.TileMode.CLAMP); c.drawPaint(p); p.shader = null
        p.color = Color.rgb(255, 233, 196); c.drawCircle(336f, 144f, 40f, p)
        p.color = hill.toInt(); c.drawPath(Path().apply { moveTo(0f, 264f); cubicTo(112f, 208f, 208f, 216f, 328f, 256f); cubicTo(448f, 296f, 544f, 296f, 640f, 240f); lineTo(640f, 400f); lineTo(0f, 400f); close() }, p)
        p.color = near.toInt(); c.drawPath(Path().apply { moveTo(0f, 328f); cubicTo(136f, 288f, 248f, 344f, 368f, 328f); cubicTo(488f, 312f, 560f, 288f, 640f, 320f); lineTo(640f, 400f); lineTo(0f, 400f); close() }, p)
    }
}

package local.orbit

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import androidx.core.content.edit
import org.json.JSONObject
import java.util.Calendar

/**
 * Timers and alarms the computer sets on this phone. Android doesn't let an app open the Clock app from the
 * background, so Orbit rings them itself through Android's alarm clock: exact even in deep sleep when
 * "Alarms & reminders" is allowed for Orbit, otherwise within a few minutes. They survive a restart.
 */
object Clock {
    private const val CH = "clock"  // the ring: alarm sound, over media
    private const val CH_WAIT = "clock_wait"  // the quiet "timer running" line
    const val STOP = "local.orbit.CLOCK_STOP"
    const val TIMER = 7100  // shortcut: one timer and one alarm at a time; a new one replaces the old
    const val ALARM = 7200
    private const val NOTE = 8000  // note reminders: 8000 + 4 × (a number from the note's id); each uses 4 ids
    private const val CH_REMIND = "reminders"
    private lateinit var app: Context

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH, "Timers and alarms", NotificationManager.IMPORTANCE_HIGH).apply {
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM), AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            enableVibration(true)
        })
        nm.createNotificationChannel(NotificationChannel(CH_WAIT, "Timers running", NotificationManager.IMPORTANCE_LOW))
        nm.createNotificationChannel(NotificationChannel(CH_REMIND, "Note reminders", NotificationManager.IMPORTANCE_HIGH))
    }

    private fun prefs() = app.getSharedPreferences("clock", Context.MODE_PRIVATE)

    /** The timer still running: when it ends (ms) and its name; null when none is. */
    fun runningTimer(ctx: Context): Pair<Long, String>? {
        val j = ctx.getSharedPreferences("clock", Context.MODE_PRIVATE).getString("$TIMER", null)
            ?.let { runCatching { JSONObject(it) }.getOrNull() } ?: return null
        return j.optLong("at").takeIf { it > System.currentTimeMillis() }?.let { it to j.optString("title") }
    }
    private fun no(msg: String) = JSONObject().put("ok", false).put("msg", msg)

    fun timer(secs: Int, label: String): JSONObject {
        if (secs !in 1..86_400) return no("A timer can run from a second to a day")
        val title = label.trim().take(80).ifEmpty { "Timer" }
        return set(TIMER, System.currentTimeMillis() + secs * 1000L, title, "Time's up", "Timer running")
            .also { if (it.optBoolean("ok")) it.put("msg", "Timer set on the phone${late(it)}") }
    }

    fun alarm(hour: Int, minute: Int, label: String): JSONObject {
        if (hour !in 0..23 || minute !in 0..59) return no("That isn't a time")
        val at = nextAt(System.currentTimeMillis(), hour, minute)
        val clock = "%d:%02d".format(hour, minute)
        return set(ALARM, at, label.trim().take(80).ifEmpty { "Alarm" }, "Alarm · $clock", "Rings at $clock")
            .also { if (it.optBoolean("ok")) it.put("msg", "Alarm set on the phone for $clock${late(it)}") }
    }

    private fun late(r: JSONObject) = if (r.optBoolean("exact")) "" else
        " (it may ring a few minutes late: allow Alarms & reminders for Orbit Link for the exact time)"

    /** The next time the clock shows hour:minute, from `now` (milliseconds), in this phone's time zone. */
    fun nextAt(now: Long, hour: Int, minute: Int): Long {
        val c = Calendar.getInstance().apply {
            timeInMillis = now
            set(Calendar.HOUR_OF_DAY, hour); set(Calendar.MINUTE, minute); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
        }
        if (c.timeInMillis <= now) c.add(Calendar.DAY_OF_YEAR, 1)
        return c.timeInMillis
    }

    private fun set(id: Int, at: Long, title: String, text: String, waiting: String): JSONObject {
        if (Build.VERSION.SDK_INT >= 33 && !PhoneSide.granted(android.Manifest.permission.POST_NOTIFICATIONS))
            return no("Allow Orbit Link's notifications on the phone")
        prefs().edit { putString("$id", JSONObject().put("at", at).put("title", title).put("text", text).toString()) }
        val exact = schedule(id, at, title, text)
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.cancel(id + 1)  // a new one replaces the old, ringing or not
        nm.notify(id, Notification.Builder(app, CH_WAIT).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(title).setContentText(waiting)
            .setWhen(at).setShowWhen(true).setUsesChronometer(id == TIMER).setChronometerCountDown(true)
            .setOngoing(true).addAction(Notification.Action.Builder(null, "Cancel", stopIntent(id, cancel = true)).build())
            .build())
        return JSONObject().put("ok", true).put("exact", exact)
    }

    /** True when Android will ring it on the minute. */
    private fun schedule(id: Int, at: Long, title: String, text: String): Boolean {
        val am = app.getSystemService(AlarmManager::class.java)
        val pi = PendingIntent.getBroadcast(app, id, Intent(app, ClockReceiver::class.java).putExtra("id", id)
            .putExtra("title", title).putExtra("text", text), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val exact = Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms()
        if (exact) {
            val show = PendingIntent.getActivity(app, id, Intent(app, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
            am.setAlarmClock(AlarmManager.AlarmClockInfo(at, show), pi)
        } else am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        return exact
    }

    private fun stopIntent(id: Int, cancel: Boolean) = PendingIntent.getBroadcast(app, id + if (cancel) 2 else 3,
        Intent(app, ClockReceiver::class.java).setAction(STOP).putExtra("id", id).putExtra("cancel", cancel),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /**
     * Notes' reminders ring on the phone too (the computer also shows them): each note's `remind` (unix seconds),
     * once, while it isn't done; reminders of notes changed or gone are taken off.
     * shortcut: two notes whose ids land on the same number (1 in 256) share a slot; the later one wins.
     */
    fun notes(list: List<JSONObject>) {
        if (!::app.isInitialized) return
        val now = System.currentTimeMillis()
        val want = list.filter { it.optLong("remind") * 1000 > now && !it.optBoolean("reminded") && !it.optBoolean("done") }
            .associateBy { NOTE + (it.optString("id").hashCode() and 0xff) * 4 }
        for (key in prefs().all.keys) key.toIntOrNull()?.let { if (it >= NOTE && it !in want) stop(it, cancel = true) }
        for ((id, n) in want) {
            val title = n.optString("title").ifBlank { n.optString("text").lineSequence().firstOrNull().orEmpty() }
                .ifBlank { n.optJSONArray("items")?.optJSONObject(0)?.optString("text").orEmpty() }.take(80).ifBlank { "Note" }
            val at = n.optLong("remind") * 1000
            val j = JSONObject().put("at", at).put("title", title).put("text", "Reminder from your notes")
            if (prefs().getString("$id", null) == j.toString()) continue
            prefs().edit { putString("$id", j.toString()) }
            schedule(id, at, title, j.getString("text"))
        }
    }

    /** Timers and alarms ring until Stop is tapped, or for a minute; a note's reminder sounds once. */
    fun ring(id: Int, title: String, text: String) {
        prefs().edit { remove("$id") }
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.cancel(id)
        if (Build.VERSION.SDK_INT >= 33 && !PhoneSide.granted(android.Manifest.permission.POST_NOTIFICATIONS)) return
        if (id >= NOTE) {
            val open = PendingIntent.getActivity(app, id, Intent(app, MainActivity::class.java).putExtra("notes", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
            nm.notify(id + 1, Notification.Builder(app, CH_REMIND).setSmallIcon(R.drawable.ic_stat_orbit)
                .setContentTitle(title).setContentText(text).setCategory(Notification.CATEGORY_REMINDER)
                .setContentIntent(open).setAutoCancel(true).build())
            return
        }
        val stop = stopIntent(id, cancel = false)
        nm.notify(id + 1, Notification.Builder(app, CH).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(title).setContentText(text).setCategory(Notification.CATEGORY_ALARM)
            .setContentIntent(stop).setDeleteIntent(stop).setTimeoutAfter(60_000)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build())
            .build().apply { flags = flags or Notification.FLAG_INSISTENT })
    }

    fun stop(id: Int, cancel: Boolean) {
        val nm = app.getSystemService(NotificationManager::class.java)
        nm.cancel(id + 1)
        if (!cancel) return
        nm.cancel(id)
        prefs().edit { remove("$id") }
        app.getSystemService(AlarmManager::class.java).cancel(PendingIntent.getBroadcast(app, id,
            Intent(app, ClockReceiver::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
    }

    /** After a restart Android has forgotten every alarm: set again the ones still ahead. */
    fun restore() {
        for ((key, v) in prefs().all) runCatching {
            val j = JSONObject(v as String)
            if (j.getLong("at") > System.currentTimeMillis()) schedule(key.toInt(), j.getLong("at"), j.getString("title"), j.getString("text"))
            else prefs().edit { remove(key) }
        }
    }
}

class ClockReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        Clock.init(c)
        val id = i.getIntExtra("id", 0)
        if (i.action == Clock.STOP) Clock.stop(id, i.getBooleanExtra("cancel", false))
        else Clock.ring(id, i.getStringExtra("title") ?: "Orbit", i.getStringExtra("text") ?: "")
    }
}

package local.orbit

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.content.edit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong

/**
 * Notifications between my phones and tablets, straight through the core (no computer needed).
 * Giving: a device that asked, and that this phone's owner allowed once ("notify.mirror"), gets each new notification
 * and each one cleared. Showing: notifications from a phone this device asked, as its own; Reply and clearing go back
 * to that phone ("notify.act", allowed once there).
 */
object PhoneNotifs {
    private lateinit var app: Context
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private const val CH = "phones"
    const val REPLY = "local.orbit.NOTIF_REPLY"
    const val CLEARED = "local.orbit.NOTIF_CLEARED"

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        nm().createNotificationChannel(NotificationChannel(CH, "From my other phones", NotificationManager.IMPORTANCE_DEFAULT))
    }

    private fun prefs() = app.getSharedPreferences("orbit", Context.MODE_PRIVATE)
    private fun nm() = app.getSystemService(NotificationManager::class.java)
    private fun set(k: String) = prefs().getStringSet(k, emptySet())!!.toSet()
    private fun put(k: String, v: Set<String>) = prefs().edit { putStringSet(k, v) }

    /** Each push numbered: pushes travel side by side and may arrive out of order, a late one is old news. */
    private val seq = AtomicLong(System.currentTimeMillis() * 1000)

    // ---------------- giving: this phone's notifications to the devices that asked ----------------

    /** Another device asks for this phone's notifications, or stops. The core has asked this phone's owner. */
    fun subscribe(from: String, on: Boolean): JSONObject {
        if (!on) put("notif_to", set("notif_to") - from)
        else if (!PhoneSide.listenerEnabled())
            return JSONObject().put("ok", false).put("msg", "Turn on notification access in Orbit Link on that phone first")
        else put("notif_to", set("notif_to") + from)
        return JSONObject().put("ok", true).apply { if (on) put("n", seq.incrementAndGet()).put("items", PhoneSide.notifList()) }
    }

    /** Devices removed from my group drop out of both lists: added again, they must ask again. */
    fun members(ids: Set<String>) {
        if (!::app.isInitialized || Core.node == null) return
        for (k in listOf("notif_to", "notif_from")) if (!ids.containsAll(set(k))) prefs().edit { putStringSet(k, set(k) intersect ids) }
    }

    /** To every device that asked and is linked now (the others get the whole list when they come back). */
    fun tell(m: JSONObject) {
        val node = Core.node ?: return
        val s = m.put("n", seq.incrementAndGet()).toString()
        val online = Core.devices.value.filter { it.online }.map { it.id }.toSet()
        for (id in set("notif_to") intersect online) scope.launch { runCatching { node.event(id, s) } }
    }

    /** Devices just linked: those that asked get the notifications as they are now. */
    fun cameOnline(ids: Set<String>) {
        val node = Core.node ?: return
        val them = set("notif_to") intersect ids
        if (them.isEmpty() || !PhoneSide.listenerEnabled()) return
        val s = JSONObject().put("t", "notifs").put("n", seq.incrementAndGet()).put("items", PhoneSide.notifList()).toString()
        for (id in them) scope.launch { runCatching { node.event(id, s) } }
    }

    // ---------------- showing: notifications from the phones this device asked ----------------

    fun following(id: String) = ::app.isInitialized && id in set("notif_from")

    /** Ask phone `id` for its notifications (its owner says yes there, once), or stop showing them. */
    fun follow(id: String, on: Boolean, done: (String) -> Unit) {
        if (on) put("notif_from", set("notif_from") + id)  // its first pushes may come before its answer
        else unfollow(id)  // here at once; if that phone can't be told now, its next push tells it again
        Core.request(id, JSONObject().put("t", if (on) "notif_subscribe" else "notif_unsubscribe")) { r ->
            val ok = r.optBoolean("ok")
            if (on && ok) got(id, JSONObject().put("t", "notifs").put("n", r.optLong("n")).put("items", r.optJSONArray("items")))
            if (on && !ok) unfollow(id)
            done(when {
                on && ok -> "${Core.name(id)}'s notifications now show here"
                on -> r.optString("msg").ifEmpty { "${Core.name(id)} said no" }
                else -> "${Core.name(id)}'s notifications no longer show here"
            })
        }
    }

    private fun unfollow(id: String) {
        put("notif_from", set("notif_from") - id)
        replace(id, null)
    }

    private val seen = ConcurrentHashMap<String, Long>()  // "from/key": the newest news about one notification
    private val since = ConcurrentHashMap<String, Long>()  // from: its last whole list, which has all news before it
    private val toldToStop = ConcurrentHashMap<String, Long>()
    private val replied = ConcurrentHashMap.newKeySet<String>()

    /** A push from another device: shown only if this device asked that one. */
    fun got(from: String, m: JSONObject) {
        if (!following(from)) {  // asked once, then stopped while it couldn't be told: tell it now (once a minute)
            val now = System.currentTimeMillis()
            if (now - (toldToStop[from] ?: 0) > 60_000) {
                toldToStop[from] = now
                Core.request(from, JSONObject().put("t", "notif_unsubscribe")) {}
            }
            return
        }
        val n = m.optLong("n")
        if (n < (since[from] ?: 0)) return
        val k = "$from/${m.optString("key")}"
        when (m.optString("t")) {
            "notif" -> if (n > (seen[k] ?: 0)) { seen[k] = n; show(from, m, quiet = replied.remove(k)) }
            "notif_gone" -> if (n > (seen[k] ?: 0)) { seen[k] = n; nm().cancel(from, m.optString("key").hashCode()) }
            "notifs" -> {
                since[from] = n
                seen.keys.removeIf { it.startsWith("$from/") }
                replace(from, m.optJSONArray("items"))
            }
        }
    }

    /** Shows exactly these, quietly: the ones already here stay (no new buzz), the rest go. */
    private fun replace(from: String, items: JSONArray?) {
        val list = (0 until (items?.length() ?: 0)).map { items!!.getJSONObject(it) }
        val ids = list.map { it.optString("key").hashCode() }.toSet()
        nm().activeNotifications.filter { it.tag == from && it.id !in ids }.forEach { nm().cancel(from, it.id) }
        list.forEach { show(from, it, quiet = true) }
    }

    private fun pending(action: String, from: String, key: String, mutable: Boolean) = PendingIntent.getBroadcast(app,
        (action + from + key).hashCode(),
        Intent(app, PhoneNotifReceiver::class.java).setAction(action).putExtra("from", from).putExtra("key", key),
        PendingIntent.FLAG_UPDATE_CURRENT or (if (mutable) PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE))

    private fun show(from: String, m: JSONObject, quiet: Boolean = false) {
        val key = m.optString("key")
        val text = m.optString("text")
        val open = PendingIntent.getActivity(app, 0, Intent(app, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val b = Notification.Builder(app, CH).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(m.optString("title").ifEmpty { m.optString("app") })
            .setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
            .setSubText("${Core.name(from)} · ${m.optString("app")}")
            .setWhen(m.optLong("time", System.currentTimeMillis())).setShowWhen(true)
            .setGroup(from).setContentIntent(open).setAutoCancel(true).setOnlyAlertOnce(true)
        if (quiet) b.setGroupAlertBehavior(Notification.GROUP_ALERT_SUMMARY)  // silent (there's no summary to alert)
        if (m.optBoolean("clearable", true)) b.setDeleteIntent(pending(CLEARED, from, key, false))
        if (m.optBoolean("reply")) b.addAction(Notification.Action.Builder(null, "Reply", pending(REPLY, from, key, true))
            .addRemoteInput(RemoteInput.Builder("text").setLabel("Reply").build()).build())
        nm().notify(from, key.hashCode(), b.build())
    }

    /** Reply typed, or swiped away, here: done on the phone it came from. */
    fun act(action: String, from: String, key: String, text: String?, finished: () -> Unit) {
        when {
            action == REPLY && !text.isNullOrBlank() -> {
                replied += "$from/$key"  // the chat's update with my reply in it comes back: no buzz for that
                Core.request(from, JSONObject().put("t", "notif_reply").put("key", key).put("text", text)) { r ->
                    nm().cancel(from, key.hashCode())  // ends the spinner; the phone's update brings it back
                    if (!r.optBoolean("ok")) OrbitLink.toast.value = r.optString("msg").ifEmpty { "${Core.name(from)} couldn't send it" }
                    finished()
                }
            }
            action == CLEARED -> Core.request(from, JSONObject().put("t", "notif_dismiss").put("key", key)) { finished() }
            else -> finished()
        }
    }
}

class PhoneNotifReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        Core.init(ctx)
        PhoneNotifs.init(ctx)
        val text = RemoteInput.getResultsFromIntent(i)?.getCharSequence("text")?.toString()
        val from = i.getStringExtra("from") ?: return
        val key = i.getStringExtra("key") ?: return
        val pending = goAsync()  // the app may not be running otherwise: keep it until the other phone has it
        PhoneNotifs.act(i.action ?: "", from, key, text) { pending.finish() }
    }
}

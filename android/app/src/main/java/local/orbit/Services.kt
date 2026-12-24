package local.orbit

import android.app.Activity
import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Bundle
import android.os.IBinder
import android.provider.Telephony
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.widget.Toast
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Keeps the link to the laptop open while the screen is off: a quiet, permanent notification. */
class LinkService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val battery = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) = PhoneSide.pushPhone()
    }
    private val woke = object : BroadcastReceiver() {  // while asleep the waits between tries stand still
        override fun onReceive(c: Context, i: Intent) = OrbitLink.wake()
    }
    private val net = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) { OrbitLink.connect(); Core.networkChanged(); PhotoBackup.kick() }
        override fun onLost(network: Network) { Core.networkChanged() }
    }

    override fun onCreate() {
        super.onCreate()
        OrbitLink.init(this)
        PhoneSide.init(this)
        Core.init(this)  // also when started at boot, before the app is opened
        startForeground(1, note(OrbitLink.state.value), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        OrbitLink.keepAlive = true
        OrbitLink.connect()
        registerReceiver(battery, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        registerReceiver(woke, IntentFilter(Intent.ACTION_SCREEN_ON).apply { addAction(Intent.ACTION_USER_PRESENT) })
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(net)
        scope.launch {
            OrbitLink.state.collect { s ->
                getSystemService(android.app.NotificationManager::class.java).notify(1, note(s))
                if (s == LinkState.Unpaired) stopSelf()
            }
        }
    }

    private fun note(s: LinkState): Notification {
        val name = OrbitLink.laptopName.value.ifEmpty { "your computer" }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, PhoneSide.CH_LINK).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(if (s == LinkState.Online) "Connected to $name" else "Looking for $name…")
            .setContentIntent(open).setOngoing(true).build()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP_RING) PhoneSide.stopRing()
        return START_STICKY
    }

    override fun onDestroy() {
        OrbitLink.keepAlive = false
        if (!OrbitLink.foreground) OrbitLink.disconnect()
        unregisterReceiver(battery)
        unregisterReceiver(woke)
        runCatching { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(net) }
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val STOP_RING = "local.orbit.STOP_RING"
        fun enabled(c: Context) = c.getSharedPreferences("orbit", Context.MODE_PRIVATE).getBoolean("background", true)
        fun start(c: Context) {
            val p = c.getSharedPreferences("orbit", Context.MODE_PRIVATE)
            if (!p.contains("token") || !enabled(c)) return
            // Android 12+ refuses this from some background moments (e.g. right after an app update): the link then
            // starts the next time the app opens, instead of crashing
            runCatching { ContextCompat.startForegroundService(c, Intent(c, LinkService::class.java)) }
        }
        fun stop(c: Context) = c.stopService(Intent(c, LinkService::class.java))
    }
}

/** Mirrors the phone's notifications (and its media session) to the laptop. */
class NotifListener : NotificationListenerService() {
    override fun onListenerConnected() {
        PhoneSide.init(this)
        PhoneSide.listener = this
        PhoneSide.watchMedia()
        if (OrbitLink.online) PhoneSide.pushAllNotifs()
    }

    override fun onListenerDisconnected() {
        PhoneSide.listener = null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) = PhoneSide.posted(sbn)
    override fun onNotificationRemoved(sbn: StatusBarNotification) = PhoneSide.removed(sbn)
}

/** A new SMS arrived: the laptop's Messages page reloads. */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        if (i.action == Telephony.Sms.Intents.SMS_RECEIVED_ACTION && OrbitLink.online) {
            OrbitLink.send(JSONObject().put("t", "sms_new"))
        }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        if (i.action != Intent.ACTION_BOOT_COMPLETED && i.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        LinkService.start(c)
        Clock.init(c)
        Clock.restore()
    }
}

/** "Share → Orbit": files go to the laptop's Downloads/Orbit, plain text goes to its clipboard. */
class ShareActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        OrbitLink.init(this)
        PhoneSide.init(this)
        val uris: List<Uri> = when (intent.action) {
            Intent.ACTION_SEND -> listOfNotNull(androidx.core.content.IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java))  // works before Android 13 too
            Intent.ACTION_SEND_MULTIPLE -> androidx.core.content.IntentCompat.getParcelableArrayListExtra(intent, Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
            else -> emptyList()
        }.filter { it.scheme == "content" }  // a file:// path could name Orbit Link's own private files: another app must not have those sent
        val text = intent.getStringExtra(Intent.EXTRA_TEXT)
        if (!OrbitLink.online) {
            OrbitLink.connect()
            Toast.makeText(this, "Not connected to the computer. Open Orbit Link and try again.", Toast.LENGTH_LONG).show()
            finish(); return
        }
        if (uris.isEmpty() && !text.isNullOrBlank()) {
            OrbitLink.send(JSONObject().put("t", "clip").put("text", text))
            Toast.makeText(this, "Copied to the computer's clipboard", Toast.LENGTH_SHORT).show()
            finish(); return
        }
        Toast.makeText(this, "Sending ${uris.size} file${if (uris.size == 1) "" else "s"} to the computer…", Toast.LENGTH_SHORT).show()
        val ctx = applicationContext
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            val ok = uris.count { runCatching { PhoneSide.sendFile(it) }.getOrDefault(false) }
            withContext(Dispatchers.Main) {
                Toast.makeText(ctx, if (ok == uris.size) "Sent to the computer" else "Sent $ok of ${uris.size}", Toast.LENGTH_SHORT).show()
                finish() // stay open (invisible) until done: the read grant on shared files ends with this activity
            }
        }
    }
}

package local.orbit

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.BatteryChargingFull
import androidx.compose.material.icons.rounded.BatteryStd
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.NotificationsActive
import androidx.compose.material.icons.rounded.Notifications
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material.icons.rounded.TabletAndroid
import androidx.compose.material.icons.rounded.Sms
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import org.json.JSONObject

/** Another phone: through the laptop both are linked to, or paired with this one directly (`direct`, the core). */
data class Peer(val id: String, val name: String, val battery: Int, val charging: Boolean, val direct: Boolean = false,
                val tablet: Boolean = false)

/**
 * Phone to phone, through a laptop both are linked to: the laptop passes a request on (`peer`), the other phone
 * answers as it would answer the laptop. What another phone may ask is decided here, on the phone asked.
 */
object Peers {
    /** Harmless: ring it, its battery, give it text, a link or a file. */
    private val OPEN = setOf("ring", "ring_stop", "phone_stats", "clip_set", "share_text")
    /** Private: only once this phone allows it ("Share with my other phones"). */
    private val PRIVATE = setOf("sms_threads", "sms_thread", "sms_send", "calls", "gallery", "albums", "photo",
        "files", "pull", "contact_photos")

    fun shares(ctx: Context) = ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE).getBoolean("share_peers", false)
    fun setShares(ctx: Context, on: Boolean) = ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE).edit()
        .putBoolean("share_peers", on).apply()

    /** The answer to another phone's request when it isn't allowed, or null to answer it normally. */
    fun refusal(m: JSONObject, shares: Boolean = shares(OrbitLink.ctx)): JSONObject? {
        if (!m.has("from")) return null  // the laptop itself asks
        val t = m.optString("t")
        if (t in OPEN || (shares && t in PRIVATE)) return null
        return JSONObject().put("ok", false).put("msg",
            if (t in PRIVATE) "${Build.MODEL} keeps that private. Turn on \"Share with my other phones\" in Orbit Link there."
            else "Another phone can't do that")
    }

    /** Asks another phone something: straight to it when paired directly, else through the laptop. */
    fun send(peer: Peer, m: JSONObject, cb: (JSONObject) -> Unit) =
        if (peer.direct) { Core.request(peer.id, m, cb); Unit } else OrbitLink.request(m.put("peer", peer.id), cb)

    fun ask(peer: Peer, m: JSONObject, ok: String? = null, then: (JSONObject) -> Unit = {}) =
        send(peer, m) { r ->
            if (!r.optBoolean("ok", true)) OrbitLink.toast.value = r.optString("msg").ifEmpty { "${peer.name} couldn't do that" }
            else ok?.let { OrbitLink.toast.value = it }
            then(r)
        }

    /** Text or a link from another phone: on the clipboard, and a notification that opens a link. */
    fun received(from: String, text: String): JSONObject {
        val ctx = OrbitLink.ctx
        val url = text.trim().takeIf { Regex("(?i)^https?://\\S+$").matches(it) }
        ctx.getSystemService(ClipboardManager::class.java)?.let { cm ->
            android.os.Handler(android.os.Looper.getMainLooper()).post { cm.setPrimaryClip(ClipData.newPlainText("From $from", text)) }
        }
        val tap = if (url != null) Intent(Intent.ACTION_VIEW, Uri.parse(url)) else ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)
        val n = Notification.Builder(ctx, PhoneSide.CH_ALERT).setSmallIcon(R.drawable.ic_stat_orbit)
            .setContentTitle(if (url != null) "Link from $from" else "From $from")
            .setContentText(if (url != null) url else "$text (copied)")
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(tap?.let { PendingIntent.getActivity(ctx, text.hashCode(), it, PendingIntent.FLAG_IMMUTABLE) })
            .setAutoCancel(true).build()
        if (Build.VERSION.SDK_INT < 33 || ctx.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED) ctx.getSystemService(NotificationManager::class.java).notify(text.hashCode(), n)
        return JSONObject().put("ok", true)
    }
}

/** The other phones on this laptop, each with what you can do to it from here. Nothing shows with only one phone.
 *  `compact` (Home, one screen): a row of chips, each opening its actions. */
@Composable
fun OtherPhones(compact: Boolean = false) {
    val relayed by OrbitLink.peers.collectAsState()
    val mine by Core.devices.collectAsState()
    val battery by Core.battery.collectAsState()
    LaunchedEffect(mine.count { it.online }) { Core.refreshBattery() }
    // paired directly first; the same phone through the laptop too is shown once
    val direct = mine.filter { it.kind == "phone" || it.kind == "tablet" }.map { d ->
        val b = battery[d.id]
        Peer(d.id, d.name, if (d.online) b?.first ?: -1 else -1, b?.second ?: false, direct = true, tablet = d.kind == "tablet")
    }
    val peers = direct + relayed.filter { r -> direct.none { it.name == r.name } }
    if (peers.isEmpty()) return
    var sendTo by remember { mutableStateOf<Peer?>(null) }
    var textTo by remember { mutableStateOf<Peer?>(null) }
    var texts by remember { mutableStateOf<Peer?>(null) }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        sendTo?.let { p -> if (p.direct) Core.sendUris(p.id, uris) else Transfers.sendToPhone(uris, p.id) }
        if (uris.isNotEmpty()) sendTo?.let { OrbitLink.toast.value = "Sending to ${it.name}" }
    }
    fun ring(p: Peer) = Peers.ask(p, JSONObject().put("t", "ring"), "${p.name} is ringing")
    fun files(p: Peer) { sendTo = p; pick.launch(arrayOf("*/*")) }
    if (compact) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (p in peers) PeerChip(p, { ring(p) }, { files(p) }, { textTo = p }) { texts = p }
    } else Card(Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text(if (peers.any { it.tablet }) "Your other phones and tablets" else "Your other phones",
                style = MaterialTheme.typography.titleSmall)
            for (p in peers) Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(if (p.tablet) Icons.Rounded.TabletAndroid else Icons.Rounded.PhoneAndroid, null, tint = Orbit.Violet,
                        modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(12.dp))
                    Text(p.name, Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                    if (p.battery >= 0) {
                        Icon(if (p.charging) Icons.Rounded.BatteryChargingFull else Icons.Rounded.BatteryStd, null,
                            tint = if (p.battery < 20 && !p.charging) Orbit.Bad else Orbit.Dim, modifier = Modifier.size(16.dp))
                        Text("${p.battery}%", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Pill(Modifier.weight(1f), Icons.Rounded.NotificationsActive, "Ring") { ring(p) }
                    Pill(Modifier.weight(1f), Icons.Rounded.UploadFile, "Files") { files(p) }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Pill(Modifier.weight(1f), Icons.Rounded.Link, "Text or link") { textTo = p }
                    Pill(Modifier.weight(1f), Icons.Rounded.Sms, "Its texts") { texts = p }
                }
                if (p.direct) {  // its notifications here too, like on a computer (asks its owner there once)
                    var on by remember(p.id) { mutableStateOf(PhoneNotifs.following(p.id)) }
                    Pill(Modifier.fillMaxWidth(), Icons.Rounded.Notifications,
                        if (on) "Its notifications show here · tap to stop" else "Show its notifications here", primary = on) {
                        PhoneNotifs.follow(p.id, !on) { msg -> on = PhoneNotifs.following(p.id); OrbitLink.toast.value = msg }
                    }
                }
            }
        }
    }
    textTo?.let { p -> ShareText(p) { textTo = null } }
    texts?.let { p -> PeerTexts(p) { texts = null } }
}

/** One other phone on Home: its name and battery; tapped, what you can do to it. */
@Composable
private fun PeerChip(p: Peer, ring: () -> Unit, files: () -> Unit, text: () -> Unit, texts: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    val haptic = LocalHapticFeedback.current
    val shape = RoundedCornerShape(20.dp)
    Box {
        Row(
            Modifier.height(40.dp).clip(shape).background(Orbit.Surface).border(1.dp, Orbit.Line, shape)
                .clickable(onClickLabel = "What to do with ${p.name}") { haptic.performHapticFeedback(HapticFeedbackType.ContextClick); open = true }
                .padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(if (p.tablet) Icons.Rounded.TabletAndroid else Icons.Rounded.PhoneAndroid, null, tint = Orbit.Violet,
                modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text(p.name, Modifier.widthIn(max = 170.dp), style = MaterialTheme.typography.labelLarge, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
            if (p.battery >= 0) {
                Spacer(Modifier.width(8.dp))
                Icon(if (p.charging) Icons.Rounded.BatteryChargingFull else Icons.Rounded.BatteryStd, null,
                    tint = if (p.battery < 20 && !p.charging) Orbit.Bad else Orbit.Dim, modifier = Modifier.size(14.dp))
                Text("${p.battery}%", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
            }
        }
        var following by remember(p.id) { mutableStateOf(PhoneNotifs.following(p.id)) }
        DropdownMenu(open, { open = false }, containerColor = Orbit.Surface) {
            listOfNotNull(
                Triple(Icons.Rounded.NotificationsActive, "Ring", ring),
                Triple(Icons.Rounded.UploadFile, "Send files", files),
                Triple(Icons.Rounded.Link, "Text or link", text),
                Triple(Icons.Rounded.Sms, "Its texts", texts),
                // its notifications here too, like on a computer (asks its owner there once)
                if (p.direct) Triple(Icons.Rounded.Notifications, if (following) "Stop its notifications here" else "Show its notifications here") {
                    PhoneNotifs.follow(p.id, !following) { msg -> following = PhoneNotifs.following(p.id); OrbitLink.toast.value = msg }
                } else null,
            ).forEach { (icon, label, act) ->
                DropdownMenuItem(text = { Text(label) }, leadingIcon = { Icon(icon, null, tint = Orbit.Violet) },
                    onClick = { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); open = false; act() })
            }
        }
    }
}

@Composable
private fun ShareText(p: Peer, close: () -> Unit) {
    val ctx = LocalContext.current
    var text by remember {
        mutableStateOf(ctx.getSystemService(ClipboardManager::class.java)?.primaryClip?.takeIf { it.itemCount > 0 }
            ?.getItemAt(0)?.coerceToText(ctx)?.toString().orEmpty().take(5000))
    }
    AlertDialog(
        onDismissRequest = close,
        icon = { Icon(Icons.Rounded.ContentPaste, null, tint = Orbit.Violet) },
        title = { Text("To ${p.name}") },
        text = {
            OutlinedTextField(text, { text = it.take(5000) }, Modifier.fillMaxWidth().heightIn(min = 96.dp),
                placeholder = { Text("A link opens there; text lands on its clipboard") })
        },
        confirmButton = {
            TextButton(enabled = text.isNotBlank(), onClick = {
                Peers.ask(p, JSONObject().put("t", "share_text").put("text", text), "Sent to ${p.name}")
                close()
            }) { Text("Send") }
        },
        dismissButton = { TextButton(onClick = close) { Text("Cancel") } },
        containerColor = Orbit.Surface,
    )
}

/** The other phone's texts: read them and answer, through the phone that has the SIM. */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun PeerTexts(p: Peer, close: () -> Unit) = ModalBottomSheet(onDismissRequest = close, containerColor = Orbit.Surface) {
    var threads by remember { mutableStateOf<List<JSONObject>?>(null) }
    var why by remember { mutableStateOf<String?>(null) }
    var open by remember { mutableStateOf<JSONObject?>(null) }
    var msgs by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var reply by remember { mutableStateOf("") }
    fun load() = Peers.send(p, JSONObject().put("t", "sms_threads")) { r ->
        if (r.optBoolean("ok")) threads = r.optJSONArray("threads").objects() else why = r.optString("msg")
    }
    fun loadThread(t: JSONObject) = Peers.send(p, JSONObject().put("t", "sms_thread").put("thread", t.optLong("thread"))) { r ->
        msgs = r.optJSONArray("messages").objects()
    }
    LaunchedEffect(p.id) { load() }
    Column(Modifier.padding(horizontal = 20.dp).padding(bottom = 24.dp).heightIn(min = 320.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (open != null) IconButton(onClick = { open = null; msgs = emptyList() }) {
                Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back")
            }
            Text(open?.let { it.optString("name").ifEmpty { it.optString("address") } } ?: "Texts on ${p.name}",
                style = MaterialTheme.typography.titleMedium)
        }
        Spacer(Modifier.height(12.dp))
        val t = open
        when {
            why != null -> Text(why!!, color = Orbit.Dim)
            threads == null -> Text("Asking ${p.name}…", color = Orbit.Dim)
            t == null -> LazyColumn(Modifier.heightIn(max = 520.dp)) {
                items(threads!!) { th ->
                    Column(Modifier.fillMaxWidth().clickable { open = th; loadThread(th) }.padding(vertical = 10.dp)) {
                        Text(th.optString("name").ifEmpty { th.optString("address") }, style = MaterialTheme.typography.bodyLarge)
                        Text(th.optString("snippet"), color = Orbit.Dim, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.labelMedium)
                    }
                }
            }
            else -> {
                LazyColumn(Modifier.heightIn(max = 420.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(msgs) { m ->
                        val out = m.optBoolean("out")
                        Box(Modifier.fillMaxWidth(), contentAlignment = if (out) Alignment.CenterEnd else Alignment.CenterStart) {
                            Text(m.optString("body"), Modifier.clip(RoundedCornerShape(14.dp)).background(if (out) Orbit.Indigo else Orbit.SurfaceHigh)
                                .padding(horizontal = 12.dp, vertical = 8.dp), color = if (out) Orbit.OnAccent else Orbit.Text)
                        }
                    }
                }
                Spacer(Modifier.height(10.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(reply, { reply = it }, Modifier.weight(1f), placeholder = { Text("Text from ${p.name}") })
                    IconButton(enabled = reply.isNotBlank(), onClick = {
                        val body = reply
                        Peers.ask(p, JSONObject().put("t", "sms_send").put("address", t.optString("address")).put("text", body),
                            "Sent from ${p.name}") { r -> if (r.optBoolean("ok")) { reply = ""; loadThread(t) } }
                    }) { Icon(Icons.AutoMirrored.Rounded.Send, "Send") }
                }
            }
        }
    }
}

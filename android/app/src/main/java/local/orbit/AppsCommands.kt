package local.orbit

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.rounded.Laptop
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Build
import androidx.compose.material.icons.rounded.Code
import androidx.compose.material.icons.rounded.Coffee
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.RestartAlt
import androidx.compose.material.icons.rounded.Screenshot
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.VolumeOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

@Composable
fun AppsScreen() {
    val apps by OrbitLink.apps.collectAsState()
    val icons by OrbitLink.icons.collectAsState()
    var q by remember { mutableStateOf("") }
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val prefs = remember { ctx.getSharedPreferences("orbit", android.content.Context.MODE_PRIVATE) }
    var onPhone by remember { mutableStateOf(prefs.getBoolean("apps_on_phone", true)) }
    val shown = apps.filter { q.isBlank() || it.optString("name").contains(q.trim(), ignoreCase = true) }
    val haptic = rememberHaptic()
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        OutlinedTextField(
            value = q, onValueChange = { q = it }, singleLine = true, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
            leadingIcon = { Icon(Icons.Rounded.Search, null) }, placeholder = { Text("Search its apps") },
            shape = RoundedCornerShape(18.dp),
        )
        Row(Modifier.fillMaxWidth().padding(bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(true to "Open on phone", false to "Open on computer").forEach { (phone, label) ->
                Pill(Modifier.weight(1f), if (phone) Icons.Rounded.PhoneAndroid else Icons.Rounded.Laptop, label, primary = onPhone == phone) {
                    onPhone = phone; prefs.edit().putBoolean("apps_on_phone", phone).apply()
                }
            }
        }
        LazyVerticalGrid(GridCells.Adaptive(84.dp), contentPadding = PaddingValues(bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(shown, key = { it.optString("id") }) { a ->
                val icon = a.optString("icon")
                LaunchedEffect(icon) { OrbitLink.icon(icon) }
                Column(
                    Modifier.clip(RoundedCornerShape(16.dp)).clickable {
                        haptic.performHapticFeedback(HapticFeedbackType.VirtualKey)
                        if (onPhone) ctx.startActivity(android.content.Intent(ctx, ScreenActivity::class.java)
                            .putExtra("app", a.optString("id")).putExtra("title", a.optString("name")))
                        else OrbitLink.act(JSONObject().put("t", "launch").put("app", a.optString("id")), "Opening ${a.optString("name")}")
                    }.padding(vertical = 10.dp, horizontal = 4.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    val bmp = icons[icon]
                    if (bmp != null) {
                        Image(bmp.asImageBitmap(), null, Modifier.size(48.dp))
                    } else {
                        Box(Modifier.size(48.dp).clip(RoundedCornerShape(14.dp)).background(Orbit.Gradient),
                            contentAlignment = Alignment.Center) {
                            Text(a.optString("name").take(1).uppercase(), fontWeight = FontWeight.Bold, fontSize = 20.sp)
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                    Text(a.optString("name"), style = MaterialTheme.typography.labelMedium, maxLines = 2,
                        overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
                }
            }
        }
    }
}

/** The icons a command can wear; the laptop keeps the same list (orbitd ICONS). */
private val ICONS = linkedMapOf(
    "terminal" to Icons.Rounded.Terminal, "code" to Icons.Rounded.Code, "bolt" to Icons.Rounded.Bolt,
    "build" to Icons.Rounded.Build, "sync" to Icons.Rounded.Sync, "download" to Icons.Rounded.Download,
    "language" to Icons.Rounded.Language, "apps" to Icons.Rounded.Apps, "folder" to Icons.Rounded.Folder,
    "music_note" to Icons.Rounded.MusicNote, "coffee" to Icons.Rounded.Coffee, "star" to Icons.Rounded.Star,
    "lock" to Icons.Rounded.Lock, "bedtime" to Icons.Rounded.Bedtime, "volume_off" to Icons.Rounded.VolumeOff,
    "screenshot" to Icons.Rounded.Screenshot, "restart_alt" to Icons.Rounded.RestartAlt,
    "power_settings_new" to Icons.Rounded.PowerSettingsNew,
)

fun commandIcon(name: String) = ICONS[name] ?: Icons.Rounded.Terminal

private data class Kind(val id: String, val label: String, val field: String, val hint: String, val icon: String)

private val KINDS = listOf(
    Kind("shell", "Command", "Command", "Runs quietly; you get a note when it's done", "terminal"),
    Kind("terminal", "Terminal", "Command", "Opens a terminal on the computer and runs it there", "code"),
    Kind("url", "Website", "Address", "Opens in the computer's browser", "language"),
    Kind("app", "App", "App", "Opens a computer app", "apps"),
)

/** One tap fills the editor with something useful to start from. */
private val TEMPLATES = listOf(
    JSONObject().put("name", "Update system").put("kind", "terminal").put("cmd", "sudo dnf upgrade -y").put("icon", "download"),
    JSONObject().put("name", "Processes").put("kind", "terminal").put("cmd", "btop || top").put("icon", "bolt"),
    JSONObject().put("name", "Downloads").put("kind", "shell").put("cmd", "xdg-open ~/Downloads").put("icon", "folder"),
    JSONObject().put("name", "GitHub").put("kind", "url").put("cmd", "https://github.com").put("icon", "language"),
)

/** Your own buttons for the laptop: tap to run, hold to change, + to add. They live on the laptop. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CommandsScreen() {
    val cmds by OrbitLink.commands.collectAsState()
    var confirm by remember { mutableStateOf<JSONObject?>(null) }
    var editing by remember { mutableStateOf<JSONObject?>(null) }
    val haptic = rememberHaptic()
    fun run(c: JSONObject) = OrbitLink.act(JSONObject().put("t", "run").put("cmd", c.optString("id")),
        if (c.optString("kind") in listOf("url", "app", "terminal")) "Opening ${c.optString("name")}" else "${c.optString("name")}: done")
    LazyVerticalGrid(GridCells.Fixed(2), Modifier.fillMaxSize().padding(horizontal = 16.dp),
        contentPadding = PaddingValues(vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        items(cmds, key = { it.optString("id") }) { c ->
            val danger = c.optBoolean("confirm")
            Card(Modifier.fillMaxWidth().height(116.dp).clip(RoundedCornerShape(Orbit.Radius)).combinedClickable(
                onClickLabel = "Run", onLongClickLabel = "Change",
                onLongClick = { haptic.performHapticFeedback(HapticFeedbackType.LongPress); editing = c },
            ) { haptic.performHapticFeedback(HapticFeedbackType.VirtualKey); if (danger) confirm = c else run(c) }) {
                Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
                    BadgeIcon(commandIcon(c.optString("icon")), if (danger) Orbit.Bad else Orbit.Violet)
                    Column {
                        Text(c.optString("name"), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(KINDS.firstOrNull { it.id == c.optString("kind", "shell") }?.label ?: "Command",
                            color = Orbit.Dim, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
        item(key = "+new") {
            Box(Modifier.fillMaxWidth().height(116.dp).clip(RoundedCornerShape(Orbit.Radius))
                .border(1.5.dp, Orbit.Line, RoundedCornerShape(Orbit.Radius))
                .clickable(onClickLabel = "Add a command") { editing = JSONObject() },
                contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Rounded.Add, null, tint = Orbit.Dim)
                    Text("New", color = Orbit.Dim, style = MaterialTheme.typography.labelLarge)
                }
            }
        }
        item(key = "+hint", span = { GridItemSpan(2) }) {
            Text("Tap to run · hold to change", color = Orbit.Dim, style = MaterialTheme.typography.labelSmall,
                textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
        }
    }
    confirm?.let { c ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text("${c.optString("name")}?") },
            text = { Text("This runs on the computer right away.") },
            confirmButton = { TextButton(onClick = { run(c); confirm = null }) { Text(c.optString("name"), color = Orbit.Bad) } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("Cancel") } },
            containerColor = Orbit.Surface,
        )
    }
    editing?.let { CommandEditor(it) { editing = null } }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CommandEditor(start: JSONObject, close: () -> Unit) {
    val isNew = start.optString("id").isEmpty()
    var name by remember { mutableStateOf(start.optString("name")) }
    var kind by remember { mutableStateOf(start.optString("kind", "shell")) }
    var cmd by remember { mutableStateOf(start.optString("cmd")) }
    var icon by remember { mutableStateOf(start.optString("icon", "terminal")) }
    var ask by remember { mutableStateOf(start.optBoolean("confirm")) }
    var busy by remember { mutableStateOf(false) }
    val apps by OrbitLink.apps.collectAsState()
    val haptic = rememberHaptic()
    val k = KINDS.first { it.id == kind }
    fun done(r: JSONObject) {
        busy = false
        if (r.optBoolean("ok")) {
            OrbitLink.commands.value = r.optJSONArray("commands").objects()
            haptic.performHapticFeedback(HapticFeedbackType.Confirm)
            close()
        } else OrbitLink.toast.value = r.optString("msg").ifEmpty { "The computer couldn't save that" }
    }
    ModalBottomSheet(onDismissRequest = close, containerColor = Orbit.Surface) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)
            .padding(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text(if (isNew) "New command" else "Change “${start.optString("name")}”", style = MaterialTheme.typography.titleLarge)
            if (isNew) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TEMPLATES.forEach { t ->
                    Text(t.optString("name"), style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(Orbit.SurfaceHigh).clickable {
                            name = t.optString("name"); kind = t.optString("kind"); cmd = t.optString("cmd"); icon = t.optString("icon")
                        }.padding(horizontal = 12.dp, vertical = 8.dp))
                }
            }
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Orbit.Navy).padding(3.dp)) {
                KINDS.forEach { x ->
                    val on = x.id == kind
                    Text(x.label, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelLarge,
                        color = if (on) Orbit.Text else Orbit.Dim,
                        modifier = Modifier.weight(1f).clip(RoundedCornerShape(9.dp))
                            .background(if (on) Orbit.SurfaceHigh else Orbit.Navy)
                            .clickable {
                                if (kind != x.id) { kind = x.id; cmd = ""; if (icon == k.icon || icon.isEmpty()) icon = x.icon }
                            }.padding(vertical = 9.dp))
                }
            }
            Text(k.hint, color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
            OutlinedTextField(name, { name = it.take(40) }, Modifier.fillMaxWidth(), label = { Text("Name") }, singleLine = true)
            if (kind == "app") {
                val picked = apps.firstOrNull { it.optString("id") == cmd }
                Text(picked?.optString("name") ?: "Pick an app", style = MaterialTheme.typography.titleSmall)
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(apps, key = { it.optString("id") }) { a ->
                        val on = a.optString("id") == cmd
                        Text(a.optString("name"), maxLines = 1, style = MaterialTheme.typography.labelLarge,
                            color = if (on) Orbit.OnAccent else Orbit.Text,
                            modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(if (on) Orbit.Indigo else Orbit.SurfaceHigh)
                                .clickable { cmd = a.optString("id"); if (name.isBlank()) name = a.optString("name") }
                                .padding(horizontal = 12.dp, vertical = 8.dp))
                    }
                }
            } else OutlinedTextField(
                cmd, { cmd = it }, Modifier.fillMaxWidth(), label = { Text(k.field) },
                placeholder = { Text(if (kind == "url") "https://…" else "e.g. sudo dnf upgrade -y") },
                textStyle = MaterialTheme.typography.bodyMedium.copy(fontFamily = Orbit.Mono),
                singleLine = kind == "url",
                keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, capitalization = KeyboardCapitalization.None,
                    keyboardType = if (kind == "url") KeyboardType.Uri else KeyboardType.Ascii),
            )
            Text("Icon", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                items(ICONS.keys.toList()) { id ->
                    val on = id == icon
                    Box(Modifier.size(42.dp).clip(RoundedCornerShape(11.dp)).background(if (on) Orbit.Indigo else Orbit.SurfaceHigh)
                        .clickable(onClickLabel = id) { icon = id }, contentAlignment = Alignment.Center) {
                        Icon(ICONS.getValue(id), id, tint = if (on) Orbit.OnAccent else Orbit.Text, modifier = Modifier.size(20.dp))
                    }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Ask before running", style = MaterialTheme.typography.titleSmall)
                    Text("For anything you wouldn't want to tap by accident", color = Orbit.Dim, style = MaterialTheme.typography.labelMedium)
                }
                Switch(ask, { ask = it }, colors = SwitchDefaults.colors(checkedTrackColor = Orbit.Indigo, checkedThumbColor = Orbit.OnAccent))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!isNew) TextButton(onClick = {
                    busy = true
                    OrbitLink.request(JSONObject().put("t", "command_delete").put("cmd", start.optString("id")), ::done)
                }, enabled = !busy) { Text("Delete", color = Orbit.Bad) }
                Spacer(Modifier.weight(1f))
                TextButton(onClick = close) { Text("Cancel") }
                androidx.compose.material3.Button(
                    enabled = !busy && name.isNotBlank() && cmd.isNotBlank(),
                    colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = Orbit.Indigo, contentColor = Orbit.OnAccent),
                    onClick = {
                        busy = true
                        val c = JSONObject().put("name", name.trim()).put("kind", kind).put("cmd", cmd.trim())
                            .put("icon", icon).put("confirm", ask)
                        if (!isNew) c.put("id", start.optString("id"))
                        OrbitLink.request(JSONObject().put("t", "command_save").put("command", c), ::done)
                    },
                ) { Text("Save") }
            }
            if (kind != "url" && kind != "app") Text("It runs as you on the computer, so it can do anything you can.",
                color = Orbit.Dim, style = MaterialTheme.typography.labelSmall)
        }
    }
}
